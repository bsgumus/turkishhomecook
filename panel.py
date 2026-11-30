#!/usr/bin/env python3
"""Tarif Paneli — tarifleri tarayıcıda yazıp siteye koyan yerel araç.

    python3 panel.py        → http://localhost:8966/panel/ tarayıcıda açılır
    Finder'da "Tarif Paneli.command" dosyasına çift tıklamak da aynı işi yapar.

Panel yalnızca bu bilgisayardan açılır (127.0.0.1).
  Kaydet   → recipes/<adres>/tr.md, en.md (ve kapak.jpg) yazılır, site yerelde yeniden üretilir.
  Yayınla  → tarif değişiklikleri commit edilip GitHub'a gönderilir; site 1-2 dakikada güncellenir.
Silinen tarifler ve fotoğraflar silinenler/ klasörüne taşınır (geri alınabilir).
"""
from __future__ import annotations

import datetime as dt
import http.server
import io
import json
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import webbrowser
from pathlib import Path

import yaml
from PIL import Image, ImageOps

import build
from build import (COVER_STEMS, DIFFICULTY, FRONT_MATTER, IMAGE_EXTS, OUT, RECIPES_DIR, ROOT, TAGS,
                   Report, SiteBuilder, fold, read_markdown_file, slugify, split_sections)

PORT = 8966
PANEL_DIR = ROOT / "panel"
TRASH_DIR = ROOT / "silinenler"
TOKEN = secrets.token_urlsafe(24)
MAX_UPLOAD = 40 * 1024 * 1024
MAX_PHOTO_SIDE = 2400
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
GROUP_RE = re.compile(r"^#{3,6}\s*(.+?)\s*#*$")
HEADINGS = {
    "tr": {"ingredients": "Malzemeler", "method": "Hazırlanışı", "tips": "Püf Noktaları"},
    "en": {"ingredients": "Ingredients", "method": "Method", "tips": "Tips"},
}
LANG_FIELDS = ("title", "subtitle", "pronunciation", "description", "yield",
               "intro", "ingredients", "method", "tips", "extras")
COVER_NAMES = {f"{stem}{ext}" for stem in COVER_STEMS for ext in IMAGE_EXTS}
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml",
                 ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
BUILD_LOCK = threading.Lock()
STATE: dict = {"snapshot": {}}


class PanelError(Exception):
    """Kullanıcıya olduğu gibi gösterilen hata."""


# ── metin dönüşümleri: formdaki "her satıra bir madde" ⇄ Markdown listesi ──────
def md_list_to_lines(text: str, groups: bool = True) -> str:
    """'- a\\n### Grup\\n- b' → 'a\\n# Grup\\nb'. Liste dışı paragraflar da birer madde olur."""
    items: list[str] = []
    new_item = True
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            new_item = True
            continue
        group = GROUP_RE.match(line)
        if group and groups:
            items.append("# " + group.group(1))
            new_item = True
            continue
        bullet = LIST_RE.match(raw)
        if bullet:
            items.append(bullet.group(1).strip())
        elif new_item or not items or items[-1].startswith("# "):
            items.append(line)
        else:
            items[-1] += " " + line  # bir önceki maddenin devamı
        new_item = False
    return "\n".join(items)


def lines_to_md_list(text: str, ordered: bool = False, groups: bool = True) -> str:
    """'a\\n# Grup\\nb' → '- a\\n\\n### Grup\\n\\n- b'. Yapıştırılmış '-', '1.' işaretleri temizlenir."""
    out: list[str] = []
    number = 0
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        if groups and line.startswith("#"):
            title = line.lstrip("#").strip()
            if title:
                out += ["", f"### {title}", ""]
                number = 0
            continue
        bullet = LIST_RE.match(line)
        if bullet:
            line = bullet.group(1).strip()
        number += 1
        out.append(f"{number}. {line}" if ordered else f"- {line}")
    return "\n".join(out).strip()


def one_line(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def block(value) -> str:
    text = str(value or "").replace("\r\n", "\n").strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def to_int(value) -> int:
    try:
        return max(0, int(float(str(value).strip().replace(",", "."))))
    except (TypeError, ValueError):
        return 0


# ── tarif okuma / yazma ────────────────────────────────────────────────────────
def site_config() -> tuple[dict, dict]:
    cfg = build.load_yaml(ROOT / "site.yml")
    lookup = {}
    for cat in cfg["categories"]:
        for alias in [cat["key"], *cat["slug"].values(), *cat["name"].values()]:
            lookup[slugify(alias)] = cat["key"]
    return cfg, lookup


def recipe_dir(slug: str) -> Path:
    if not SLUG_RE.match(slug or ""):
        raise PanelError("Adres yalnız küçük harf, rakam ve tire içerebilir (ör. etli-nohut).")
    return RECIPES_DIR / slug


def fields_from_markdown(meta: dict, body: str) -> dict:
    intro, sections = split_sections(body)
    fields = {key: "" for key in LANG_FIELDS}
    for key in ("title", "subtitle", "pronunciation", "description", "yield"):
        fields[key] = one_line(meta.get(key))
    fields["intro"] = intro
    extras = []
    for title, key, text in sections:
        if key in ("ingredients", "method", "tips"):
            lines = md_list_to_lines(text, groups=key != "tips")
            fields[key] = f"{fields[key]}\n{lines}".strip() if fields[key] else lines
        else:
            extras.append(f"## {title}\n\n{text}".strip())
    fields["extras"] = "\n\n".join(extras)
    return fields


def shared_from(metas: list[dict], lookup: dict) -> dict:
    def first(key):
        for meta in metas:
            if meta.get(key) not in (None, "", []):
                return meta[key]
        return None

    date = first("date")
    if isinstance(date, (dt.date, dt.datetime)):
        date = date.isoformat()[:10]
    tags = []
    raw_tags = first("tags") or []
    for tag in raw_tags if isinstance(raw_tags, list) else [raw_tags]:
        key = TAGS.get(fold(str(tag)))
        if key and key not in tags:
            tags.append(key)
    category = first("category")
    return {
        "category": lookup.get(slugify(str(category)), "") if category else "",
        "prep": to_int(first("prep")),
        "cook": to_int(first("cook")),
        "rest": to_int(first("rest")),
        "serves": to_int(first("serves")),
        "difficulty": DIFFICULTY.get(fold(str(first("difficulty") or "")), "easy"),
        "tags": tags,
        "date": str(date or dt.date.today().isoformat()),
        "draft": bool(first("draft")),
        "image": one_line(first("image")),
    }


def find_cover(folder: Path, name: str = "") -> Path | None:
    if name and (folder / name).is_file():
        return folder / name
    if folder.is_dir():
        for item in sorted(folder.iterdir()):
            if item.name.lower() in COVER_NAMES and item.is_file():
                return item
    return None


def recipe_paths(slug: str) -> dict:
    builder = SiteBuilder()
    return {lang: builder.url(builder.path_recipe(lang, slug)) for lang in builder.langs}


def read_recipe(slug: str) -> dict:
    folder = recipe_dir(slug)
    if not folder.is_dir():
        raise PanelError("Tarif bulunamadı (silinmiş olabilir).")
    _, lookup = site_config()
    report = Report()
    langs, metas = {}, []
    for lang in ("tr", "en"):
        path = folder / f"{lang}.md"
        if path.exists():
            parsed = read_markdown_file(path, report)
            if parsed:
                meta, body = parsed
                metas.append(meta)
                langs[lang] = fields_from_markdown(meta, body)
    if report.errors:
        raise PanelError(" · ".join(report.errors))
    shared = shared_from(metas, lookup)
    cover = find_cover(folder, shared["image"])
    return {
        "slug": slug,
        "shared": shared,
        "tr": langs.get("tr"),
        "en": langs.get("en"),
        "photo": f"/api/recipes/{slug}/photo?v={cover.stat().st_mtime_ns}" if cover else None,
        "paths": recipe_paths(slug),
    }


def compose(lang: str, shared: dict, fields: dict) -> str:
    meta: dict = {"title": one_line(fields.get("title"))}
    if lang != "tr":
        for key in ("subtitle", "pronunciation"):
            if one_line(fields.get(key)):
                meta[key] = one_line(fields.get(key))
    if one_line(fields.get("description")):
        meta["description"] = one_line(fields.get("description"))
    meta["category"] = shared["category"]
    for key in ("prep", "cook", "rest", "serves"):
        meta[key] = shared[key]
    if one_line(fields.get("yield")):
        meta["yield"] = one_line(fields.get("yield"))
    meta["difficulty"] = shared["difficulty"]
    meta["tags"] = shared["tags"]
    meta["date"] = shared["date"]
    if shared.get("draft"):
        meta["draft"] = True
    if shared.get("image"):
        meta["image"] = shared["image"]
    head = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=10_000, default_flow_style=None).strip()
    titles = HEADINGS["tr" if lang == "tr" else "en"]
    parts = [f"---\n{head}\n---"]
    if block(fields.get("intro")):
        parts.append(block(fields.get("intro")))
    for key, ordered, groups in (("ingredients", False, True), ("method", True, True), ("tips", False, False)):
        listing = lines_to_md_list(fields.get(key) or "", ordered=ordered, groups=groups)
        if listing:
            parts.append(f"## {titles[key]}\n\n{listing}")
    if block(fields.get("extras")):
        parts.append(block(fields.get("extras")))
    return "\n\n".join(parts) + "\n"


def normalize_shared(raw: dict) -> dict:
    _, lookup = site_config()
    category = lookup.get(slugify(str(raw.get("category") or "")))
    if not category:
        raise PanelError("Bir kategori seçin.")
    try:
        date = dt.date.fromisoformat(str(raw.get("date") or dt.date.today().isoformat())[:10])
    except ValueError:
        raise PanelError("Tarih YYYY-AA-GG biçiminde olmalı.") from None
    tags = [tag for tag in ("vegetarian", "vegan") if tag in (raw.get("tags") or [])]
    if "vegan" in tags and "vegetarian" in tags:
        tags.remove("vegetarian")
    return {
        "category": category,
        **{key: to_int(raw.get(key)) for key in ("prep", "cook", "rest", "serves")},
        "difficulty": DIFFICULTY.get(fold(str(raw.get("difficulty") or "easy")), "easy"),
        "tags": tags,
        "date": date,
        "draft": bool(raw.get("draft")),
        "image": one_line(raw.get("image")),
    }


def move_to_trash(path: Path, label: str) -> Path:
    TRASH_DIR.mkdir(exist_ok=True)
    target = TRASH_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}-{label}"
    shutil.move(str(path), str(target))
    return target


def write_recipe(slug: str, payload: dict) -> None:
    folder = recipe_dir(slug)
    is_new = bool(payload.get("is_new"))
    if is_new and folder.exists():
        raise PanelError(f"“{slug}” adresiyle bir tarif zaten var; adresi değiştirin.")
    if not is_new and not folder.is_dir():
        raise PanelError("Tarif bulunamadı (silinmiş olabilir).")
    tr = payload.get("tr") or {}
    if not one_line(tr.get("title")):
        raise PanelError("Tarifin adını yazın.")
    shared = normalize_shared(payload.get("shared") or {})
    if shared["image"] and not (folder / shared["image"]).is_file():
        shared["image"] = ""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "tr.md").write_text(compose("tr", shared, tr), encoding="utf-8")
    en_path = folder / "en.md"
    if payload.get("en_enabled"):
        en = dict(payload.get("en") or {})
        if not one_line(en.get("title")):
            en["title"] = tr["title"]
        en_path.write_text(compose("en", shared, en), encoding="utf-8")
    elif en_path.exists():
        move_to_trash(en_path, f"{slug}-en.md")


def drop_image_field(folder: Path) -> None:
    """Yeni kapak yüklenince ön bilgideki eski 'image:' satırını kaldırır (kapak.jpg kullanılsın)."""
    for lang in ("tr", "en"):
        path = folder / f"{lang}.md"
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        match = FRONT_MATTER.match(text)
        if match and re.search(r"(?m)^image:", match.group(1)):
            head = re.sub(r"(?m)^image:.*(?:\n|$)", "", match.group(1)).rstrip()
            path.write_text(f"---\n{head}\n---\n{match.group(2)}", encoding="utf-8")


def open_image(data: bytes, filename: str) -> Image.Image:
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        return image
    except Exception:
        pass
    if shutil.which("sips"):  # macOS: iPhone HEIC fotoğraflarını JPEG'e çevirir
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / ("giris" + (Path(filename).suffix.lower() or ".heic"))
            source.write_bytes(data)
            target = Path(tmp) / "cikis.jpg"
            done = subprocess.run(["sips", "-s", "format", "jpeg", str(source), "--out", str(target)],
                                  capture_output=True, timeout=90)
            if done.returncode == 0 and target.exists():
                image = Image.open(target)
                image.load()
                return image
    raise PanelError("Bu dosya fotoğraf olarak açılamadı. JPG, PNG ya da iPhone HEIC deneyin.")


def save_photo(slug: str, data: bytes, filename: str) -> None:
    folder = recipe_dir(slug)
    if not folder.is_dir():
        raise PanelError("Önce tarifi kaydedin, sonra fotoğraf ekleyin.")
    if not data:
        raise PanelError("Dosya boş görünüyor.")
    if len(data) > MAX_UPLOAD:
        raise PanelError("Fotoğraf 40 MB'tan büyük; daha küçük bir dosya seçin.")
    image = open_image(data, filename)
    icc = image.info.get("icc_profile")
    image = ImageOps.exif_transpose(image)  # telefonun yön bilgisini uygula
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        image = Image.new("RGB", rgba.size, (251, 247, 241))
        image.paste(rgba, mask=rgba.getchannel("A"))
    elif image.mode != "RGB":
        image = image.convert("RGB")
    image.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE), Image.LANCZOS)
    for old in list(folder.iterdir()):
        if old.is_file() and old.name.lower() in COVER_NAMES:
            move_to_trash(old, f"{slug}-{old.name}")
    extra = {"icc_profile": icc} if icc else {}
    # EXIF (konum dahil) bilerek yazılmıyor: depo herkese açık
    image.save(folder / "kapak.jpg", "JPEG", quality=90, optimize=True, progressive=True, **extra)
    drop_image_field(folder)


def remove_photo(slug: str) -> None:
    folder = recipe_dir(slug)
    for old in list(folder.iterdir()) if folder.is_dir() else []:
        if old.is_file() and old.name.lower() in COVER_NAMES:
            move_to_trash(old, f"{slug}-{old.name}")
    drop_image_field(folder)


def delete_recipe(slug: str) -> None:
    folder = recipe_dir(slug)
    if not folder.is_dir():
        raise PanelError("Tarif bulunamadı.")
    move_to_trash(folder, slug)


def list_recipes() -> list[dict]:
    changes = {item["slug"]: item["kind"] for item in git_state()["changes"]}
    items = []
    for folder in sorted(RECIPES_DIR.iterdir()) if RECIPES_DIR.exists() else []:
        if not folder.is_dir() or folder.name.startswith(("_", ".")):
            continue
        try:
            recipe = read_recipe(folder.name)
        except PanelError as exc:
            items.append({"slug": folder.name, "title": folder.name, "error": str(exc), "date": "",
                          "change": changes.get(folder.name)})
            continue
        tr, en = recipe["tr"] or {}, recipe["en"] or {}
        items.append({
            "slug": folder.name,
            "title": tr.get("title") or en.get("title") or folder.name,
            "subtitle": en.get("subtitle", ""),
            "category": recipe["shared"]["category"],
            "draft": recipe["shared"]["draft"],
            "has_tr": bool(recipe["tr"]),
            "has_en": bool(recipe["en"]),
            "photo": bool(recipe["photo"]),
            "date": recipe["shared"]["date"],
            "change": changes.get(folder.name),
        })
    items.sort(key=lambda item: (item["date"] or "", fold(item["title"])), reverse=False)
    items.sort(key=lambda item: item["date"] or "", reverse=True)
    return items


def unique_slug(title: str) -> str:
    base = slugify(title) or "tarif"
    slug, n = base, 2
    while (RECIPES_DIR / slug).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


def parse_markdown(text: str) -> dict:
    text = (text or "").replace("\r\n", "\n").strip()
    fenced = re.match(r"^```[\w-]*\n(.*?)\n```$", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    match = FRONT_MATTER.match(text)
    meta, body = {}, text
    if match:
        try:
            loaded = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError as exc:
            raise PanelError(f"Metnin başındaki bilgi bloğu okunamadı: {exc}") from None
        meta, body = (loaded if isinstance(loaded, dict) else {}), match.group(2)
    return fields_from_markdown(meta, body)


# ── git ────────────────────────────────────────────────────────────────────────
def git(*args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def git_state() -> dict:
    if not (ROOT / ".git").exists():
        return {"changes": [], "ahead": 0, "repo": None}
    status = git("-c", "core.quotePath=false", "status", "--porcelain=v1", "-uall", "--", "recipes")
    kinds: dict[str, set] = {}
    for line in status.stdout.splitlines():
        code, path = line[:2], line[3:].split(" -> ")[-1].strip('"')
        parts = Path(path).parts
        if len(parts) >= 2 and parts[0] == "recipes" and not parts[1].startswith(("_", ".")):
            kinds.setdefault(parts[1], set()).add("??" if code == "??" else ("D" if "D" in code else "M"))
    changes = []
    for slug, codes in sorted(kinds.items()):
        exists = (RECIPES_DIR / slug).is_dir()
        kind = "silindi" if not exists else ("yeni" if codes == {"??"} and not tracked(slug) else "değişti")
        changes.append({"slug": slug, "kind": kind})
    ahead = git("rev-list", "--count", "@{u}..HEAD")
    remote = git("remote", "get-url", "origin").stdout.strip()
    repo = re.sub(r"\.git$", "", re.sub(r"^git@github\.com:", "https://github.com/", remote)) if remote else None
    return {"changes": changes, "ahead": int(ahead.stdout.strip() or 0) if ahead.returncode == 0 else 0, "repo": repo}


def tracked(slug: str) -> bool:
    return bool(git("ls-files", "--", f"recipes/{slug}").stdout.strip())


def recipe_title(slug: str) -> str:
    path = RECIPES_DIR / slug / "tr.md"
    if path.exists():
        parsed = read_markdown_file(path, Report())
        if parsed and parsed[0].get("title"):
            return one_line(parsed[0]["title"])
    return slug


def publish(message: str = "") -> dict:
    state = git_state()
    log = []
    if state["changes"]:
        names = [recipe_title(c["slug"]) if c["kind"] != "silindi" else f"{c['slug']} (silindi)" for c in state["changes"]]
        auto = ("Tarif: " if len(names) == 1 else "Tarifler: ") + ", ".join(names)
        msg = one_line(message) or (auto if len(auto) <= 72 else auto[:69] + "…")
        add = git("add", "-A", "--", "recipes")
        commit = git("commit", "-m", msg)
        if add.returncode or commit.returncode:
            raise PanelError("Kayıt (commit) yapılamadı: " + (commit.stderr or add.stderr or commit.stdout).strip()[-500:])
        log.append(commit.stdout.strip().splitlines()[0] if commit.stdout.strip() else msg)
    elif not state["ahead"]:
        raise PanelError("Yayınlanacak değişiklik yok.")
    pull = git("pull", "--rebase", "--autostash")
    if pull.returncode:
        git("rebase", "--abort")
        raise PanelError("GitHub'daki değişikliklerle birleştirilemedi; internet bağlantısını kontrol edin. "
                         + pull.stderr.strip()[-400:])
    push = git("push")
    if push.returncode:
        raise PanelError("GitHub'a gönderilemedi: " + push.stderr.strip()[-500:])
    sha = git("rev-parse", "--short", "HEAD").stdout.strip()
    log.append(f"Gönderildi ({sha}).")
    return {"ok": True, "commit": sha, "log": log, "actions": f"{state['repo']}/actions" if state["repo"] else None}


def sync_with_github() -> None:
    if not (ROOT / ".git").exists():
        return
    pull = git("pull", "--ff-only", timeout=40)
    if pull.returncode == 0:
        print("✓ GitHub ile eşit" + ("" if "Already up to date" in pull.stdout else " (yeni değişiklikler indirildi)"))
    else:
        print("! GitHub ile eşitlenemedi (çevrimdışı olabilir); yerel kopyayla devam ediliyor.")


# ── site üretimi ───────────────────────────────────────────────────────────────
def rebuild() -> Report:
    with BUILD_LOCK:
        builder = SiteBuilder(drafts=True)
        report = builder.build()
        STATE["snapshot"] = build.snapshot()
        return report


def messages_for(report: Report, slug: str) -> dict:
    needle = f"recipes/{slug}"
    return {"warnings": [m for m in report.warnings if needle in m],
            "errors": [m for m in report.errors if needle in m]}


def watch() -> None:
    while True:
        time.sleep(1)
        current = build.snapshot()
        if current != STATE["snapshot"] and not BUILD_LOCK.locked():
            try:
                rebuild()
            except Exception as exc:  # şablon hatası vb.
                print(f"✗ {exc}", file=sys.stderr)


# ── HTTP ───────────────────────────────────────────────────────────────────────
class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(OUT), **kwargs)

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def host_ok(self) -> bool:
        return (self.headers.get("Host") or "").lower() in {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}

    def send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, data, status: int = 200) -> None:
        self.send_bytes(json.dumps(data, ensure_ascii=False, default=str).encode("utf-8"),
                        "application/json; charset=utf-8", status)

    def send_error(self, code, message=None, explain=None):
        page = OUT / "404.html"
        if code == 404 and page.exists():
            self.send_bytes(page.read_bytes(), "text/html; charset=utf-8", 404)
        else:
            super().send_error(code, message, explain)

    def do_GET(self):
        if not self.host_ok():
            return self.send_error(403)
        path = urllib.parse.urlsplit(self.path).path
        if path in ("/panel", "/panel/"):
            html = (PANEL_DIR / "index.html").read_text(encoding="utf-8").replace("__PANEL_TOKEN__", TOKEN)
            return self.send_bytes(html.encode("utf-8"), "text/html; charset=utf-8")
        if path.startswith("/panel/"):
            name = path[len("/panel/"):]
            file = (PANEL_DIR / name).resolve()
            if PANEL_DIR.resolve() in file.parents and file.is_file():
                return self.send_bytes(file.read_bytes(), CONTENT_TYPES.get(file.suffix, "application/octet-stream"))
            return self.send_error(404)
        if path.startswith("/api/"):
            return self.api("GET", path)
        return super().do_GET()

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def dispatch(self, method: str) -> None:
        if not self.host_ok():
            return self.send_error(403)
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/api/"):
            return self.api(method, path)
        self.send_error(405)

    def body_bytes(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_UPLOAD:
            raise PanelError("Dosya çok büyük.")
        return self.rfile.read(length) if length else b""

    def body_json(self) -> dict:
        raw = self.body_bytes()
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            raise PanelError("İstek okunamadı.") from None

    def api(self, method: str, path: str) -> None:
        parts = [urllib.parse.unquote(p) for p in path.strip("/").split("/")[1:]]
        if method == "GET" and len(parts) == 3 and parts[0] == "recipes" and parts[2] == "photo":
            try:
                cover = find_cover(recipe_dir(parts[1]), read_recipe(parts[1])["shared"]["image"])
            except PanelError:
                cover = None
            if not cover:
                return self.send_error(404)
            return self.send_bytes(cover.read_bytes(), CONTENT_TYPES.get(cover.suffix.lower(), "image/jpeg"))
        if not secrets.compare_digest(self.headers.get("X-Panel-Token", ""), TOKEN):
            return self.send_json({"error": "Yetkisiz istek. Paneli yeniden açın."}, 403)
        try:
            self.send_json(self.route(method, parts))
        except PanelError as exc:
            self.send_json({"error": str(exc)}, 400)
        except Exception as exc:  # beklenmeyen: panel çalışmaya devam etsin
            traceback.print_exc()
            self.send_json({"error": f"Beklenmeyen hata: {exc}"}, 500)

    def route(self, method: str, parts: list[str]):
        head = parts[0] if parts else ""
        if method == "GET" and parts == ["meta"]:
            cfg, _ = site_config()
            return {
                "categories": [{"key": c["key"], "name": c["name"]["tr"], "color": c["color"], "motif": c["motif"]}
                               for c in cfg["categories"]],
                "today": dt.date.today().isoformat(),
                "site": cfg["url"],
            }
        if method == "GET" and parts == ["recipes"]:
            return {"recipes": list_recipes()}
        if method == "GET" and parts == ["slug"]:
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return {"slug": unique_slug((query.get("title") or [""])[0])}
        if head == "recipes" and len(parts) == 2:
            slug = parts[1]
            if method == "GET":
                return read_recipe(slug)
            if method == "PUT":
                write_recipe(slug, self.body_json())
                report = rebuild()
                return {"ok": True, "recipe": read_recipe(slug), **messages_for(report, slug)}
            if method == "DELETE":
                delete_recipe(slug)
                rebuild()
                return {"ok": True}
        if head == "recipes" and len(parts) == 3 and parts[2] == "photo":
            slug = parts[1]
            if method == "POST":
                name = urllib.parse.unquote(self.headers.get("X-Filename") or "foto.jpg")
                save_photo(slug, self.body_bytes(), name)
            elif method == "DELETE":
                remove_photo(slug)
            else:
                raise PanelError("Desteklenmeyen istek.")
            report = rebuild()
            return {"ok": True, "recipe": read_recipe(slug), **messages_for(report, slug)}
        if method == "POST" and parts == ["export"]:
            data = self.body_json()
            shared = normalize_shared(data.get("shared") or {})
            return {"markdown": compose(data.get("lang") or "tr", shared, data.get("fields") or {})}
        if method == "POST" and parts == ["parse"]:
            return {"fields": parse_markdown(self.body_json().get("markdown") or "")}
        if method == "GET" and parts == ["git"]:
            return git_state()
        if method == "POST" and parts == ["publish"]:
            return publish(self.body_json().get("message") or "")
        raise PanelError("Bilinmeyen istek.")


def main(argv: list[str] | None = None) -> None:
    global PORT
    args = list(sys.argv[1:] if argv is None else argv)
    if "--port" in args:
        PORT = int(args[args.index("--port") + 1])
    sys.stdout.reconfigure(line_buffering=True)
    url = f"http://localhost:{PORT}/panel/"
    print("Turkish Home Cook — Tarif Paneli")
    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Panel zaten açık görünüyor: {url}")
        if "--no-browser" not in args:
            webbrowser.open(url)
        return
    if "--no-sync" not in args:
        sync_with_github()
    report = rebuild()
    print(f"✓ Site üretildi ({len(report.warnings)} uyarı, {len(report.errors)} hata)")
    threading.Thread(target=watch, daemon=True).start()
    print(f"→ {url}\n  Kapatmak için bu pencereyi kapatın ya da Ctrl+C'ye basın.")
    if "--no-browser" not in args:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nPanel kapandı.")


if __name__ == "__main__":
    main()
