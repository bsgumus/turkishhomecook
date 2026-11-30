#!/usr/bin/env python3
"""Turkish Home Cook — site üreticisi (static site builder).

    python3 build.py                     siteyi _site/ klasörüne üretir
    python3 build.py serve               üretir, http://localhost:8965 adresinde açar,
                                         dosya kaydedildikçe yeniden üretir
    python3 build.py yeni "Karnıyarık"   recipes/karniyarik/ klasörünü şablondan açar

    --drafts   "draft: true" işaretli tarifleri de üretir (serve'de hep açık)

Tarif biçimi ve kategoriler için README.md'ye bakın.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import http.server
import json
import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from markupsafe import Markup
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "_site"
MEDIA_CACHE = ROOT / ".cache" / "media"
RECIPES_DIR = ROOT / "recipes"
PAGES_DIR = ROOT / "pages"
STATIC_DIR = ROOT / "static"
TEMPLATES_DIR = ROOT / "templates"
PORT = 8965

IMAGE_WIDTHS = (480, 960, 1440)
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
COVER_STEMS = ("kapak", "cover", "photo", "foto")
# Bu alanları tr.md ya da en.md'den birine yazmak yeter; öteki dil aynısını kullanır.
SHARED_FIELDS = ("category", "prep", "cook", "rest", "serves", "difficulty", "tags", "date", "image", "draft")
DIFFICULTY = {"easy": "easy", "kolay": "easy", "medium": "medium", "orta": "medium", "hard": "hard", "zor": "hard"}
TAGS = {"vegetarian": "vegetarian", "vejetaryen": "vegetarian", "vegan": "vegan"}
SECTION_NAMES = {
    "ingredients": {"ingredients", "malzemeler", "malzeme"},
    "method": {"method", "instructions", "directions", "preparation",
               "hazirlanisi", "hazirlanis", "yapilisi", "yapilis"},
    "tips": {"tips", "tip", "notes", "puf noktalari", "puf noktasi", "ipuclari", "notlar"},
}
MD_EXTENSIONS = ["extra", "sane_lists", "smarty"]

_TR_FOLD = str.maketrans("çÇğĞıIİöÖşŞüÜâÂîÎûÛ", "ccggiiioossuuaaiiuu")


# ── küçük yardımcılar ──────────────────────────────────────────────────────────
def fold(text: str) -> str:
    """Arama ve karşılaştırma için: küçük harf, Türkçe işaretler sade ('Çorba' → 'corba')."""
    text = unicodedata.normalize("NFC", str(text)).translate(_TR_FOLD)
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return text.lower()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(text)).strip("-")


def plain(fragment: str) -> str:
    """HTML parçasından düz metin."""
    text = re.sub(r"</?(?:p|li|br|h\d|ul|ol|div|tr|td|th)\b[^>]*>", " ", fragment)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",.;:—–- ")
    return cut + "…"


def md_to_html(text: str) -> str:
    return markdown.markdown(text, extensions=MD_EXTENSIONS, output_format="html") if text.strip() else ""


def rel(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def iso_duration(minutes: int) -> str:
    hours, mins = divmod(int(minutes), 60)
    return "PT" + (f"{hours}H" if hours else "") + (f"{mins}M" if mins or not hours else "")


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self._seen: set[str] = set()

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        if message not in self._seen:
            self._seen.add(message)
            self.warnings.append(message)


FRONT_MATTER = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)(.*)\Z", re.S)


def read_markdown_file(path: Path, report: Report) -> tuple[dict, str] | None:
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    match = FRONT_MATTER.match(text)
    if not match:
        report.error(f"{rel(path)}: dosya '---' satırlarıyla çevrili bir bilgi bloğuyla başlamalı")
        return None
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        report.error(f"{rel(path)}: üstteki bilgi bloğu okunamadı (YAML) — {exc}")
        return None
    if not isinstance(meta, dict):
        report.error(f"{rel(path)}: üstteki bilgi bloğu 'alan: değer' satırlarından oluşmalı")
        return None
    return meta, match.group(2)


# ── tarif gövdesini bölümlere ayırma ──────────────────────────────────────────
HEADING2 = re.compile(r"^##(?!#)[ \t]*(.+?)[ \t#]*$")
LIST_ITEM = re.compile(r"<li>(.*?)</li>", re.S)
IMG_TAG = re.compile(r'<img([^>]*?)\ssrc="([^"]+)"([^>]*)>')


def section_key(title: str) -> str | None:
    name = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", "", fold(title))).strip()
    for key, names in SECTION_NAMES.items():
        if name in names:
            return key
    return None


def split_sections(body: str) -> tuple[str, list[tuple[str, str | None, str]]]:
    intro: list[str] = []
    sections: list[dict] = []
    current: dict | None = None
    in_fence = False
    for line in body.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
        match = None if in_fence else HEADING2.match(line)
        if match:
            title = match.group(1).strip()
            current = {"title": title, "key": section_key(title), "lines": []}
            sections.append(current)
        elif current is None:
            intro.append(line)
        else:
            current["lines"].append(line)
    return "\n".join(intro).strip(), [(s["title"], s["key"], "\n".join(s["lines"]).strip()) for s in sections]


def unwrap_paragraph(fragment: str) -> str:
    fragment = fragment.strip()
    match = re.fullmatch(r"<p>(.*?)</p>", fragment, re.S)
    return match.group(1) if match and "<p>" not in match.group(1) else fragment


def build_ingredients(html_text: str) -> tuple[str, list[str]]:
    items: list[str] = []

    def item(match: re.Match) -> str:
        inner = unwrap_paragraph(match.group(1))
        items.append(plain(inner))
        return f'<li><label class="ing"><input type="checkbox"><span>{inner}</span></label></li>'

    html_text = LIST_ITEM.sub(item, html_text)
    html_text = html_text.replace("<ul>", '<ul class="ing-list">').replace("<h3>", '<h3 class="ing-group">')
    return html_text, items


def build_method(html_text: str) -> tuple[str, list[str]]:
    steps: list[str] = []

    def item(match: re.Match) -> str:
        inner = match.group(1).strip()
        steps.append(plain(inner))
        return f'<li class="step"><div class="step-body">{inner}</div></li>'

    html_text = LIST_ITEM.sub(item, html_text)
    html_text = re.sub(r"<ol(\s[^>]*)?>", lambda m: f'<ol class="steps"{m.group(1) or ""}>', html_text)
    html_text = html_text.replace("<h3>", '<h3 class="step-group">')
    if not steps:
        steps = [plain(p) for p in re.findall(r"<p>(.*?)</p>", html_text, re.S)]
    return html_text, steps


# ── görseller ──────────────────────────────────────────────────────────────────
def has_gps(path: Path) -> bool:
    """Fotoğrafın EXIF'inde konum (GPS) bilgisi var mı?"""
    try:
        with Image.open(path) as image:
            return bool(image.getexif().get_ifd(0x8825))
    except Exception:
        return False


class Media:
    """Fotoğrafları WebP boylarına çevirir; telefonun yön bilgisini uygular, konum (EXIF) bilgisini atar."""

    def __init__(self) -> None:
        self.used: set[tuple[str, str]] = set()

    def process(self, src: Path, slug: str) -> dict:
        stem = slugify(src.stem) or "gorsel"
        folder = MEDIA_CACHE / slug
        folder.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(src.read_bytes()).hexdigest()[:12]
        index_file = folder / f"{stem}.json"
        info = None
        if index_file.exists():
            try:
                cached = json.loads(index_file.read_text())
                files = [v["file"] for v in cached["variants"]] + [cached["og"]]
                if cached.get("digest") == digest and all((folder / f).exists() for f in files):
                    info = cached
            except (ValueError, KeyError):
                info = None
        if info is None:
            info = self._encode(src, folder, stem, digest)
            index_file.write_text(json.dumps(info))
        for variant in info["variants"]:
            self.used.add((slug, variant["file"]))
        self.used.add((slug, info["og"]))
        return info

    @staticmethod
    def _encode(src: Path, folder: Path, stem: str, digest: str) -> dict:
        with Image.open(src) as original:
            icc = original.info.get("icc_profile")
            image = ImageOps.exif_transpose(original)
            if image.mode in ("RGBA", "LA", "P"):
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, (251, 247, 241))
                image.paste(rgba, mask=rgba.getchannel("A"))
            elif image.mode != "RGB":
                image = image.convert("RGB")
            extra = {"icc_profile": icc} if icc else {}
            width, height = image.size
            variants = []
            for target in IMAGE_WIDTHS:
                if variants and target > width:
                    break
                w = min(target, width)
                h = max(1, round(height * w / width))
                name = f"{stem}-{w}.webp"
                image.resize((w, h), Image.LANCZOS).save(folder / name, "WEBP", quality=80, method=6, **extra)
                variants.append({"w": w, "h": h, "file": name})
                if w == width:
                    break
            og = f"{stem}-og.jpg"
            ImageOps.fit(image, (1200, 630), Image.LANCZOS).save(
                folder / og, "JPEG", quality=84, optimize=True, progressive=True, **extra)
        return {"digest": digest, "w": width, "h": height, "variants": variants, "og": og}

    def copy_to(self, out: Path) -> None:
        for slug, name in sorted(self.used):
            target = out / "media" / slug / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(MEDIA_CACHE / slug / name, target)


# ── site ───────────────────────────────────────────────────────────────────────
class SiteBuilder:
    def __init__(self, drafts: bool = False) -> None:
        self.report = Report()
        self.drafts = drafts
        self.config = load_yaml(ROOT / "site.yml")
        self.strings = load_yaml(ROOT / "strings.yml")
        self.langs: list[str] = list(self.config["languages"])
        self.default_lang: str = self.config.get("default_lang", self.langs[0])
        self.base_path = (self.config.get("base_path") or "").rstrip("/")
        self.origin = self.config["url"].rstrip("/")
        self.media = Media()
        self.asset_versions: dict[str, str] = {}
        self.sitemap: list[tuple[str, dict[str, str]]] = []
        self.out = OUT
        self.categories = {c["key"]: c for c in self.config["categories"]}
        self.category_lookup: dict[str, str] = {}
        for cat in self.config["categories"]:
            for alias in [cat["key"], *cat["slug"].values(), *cat["name"].values()]:
                self.category_lookup[slugify(alias)] = cat["key"]
        self.env = Environment(
            loader=FileSystemLoader(TEMPLATES_DIR),
            autoescape=True,
            trim_blocks=True,
            lstrip_blocks=True,
            undefined=StrictUndefined,
        )
        self.env.globals.update(url=self.url, asset=self.asset, site=self.config, year=dt.date.today().year)

    # adresler
    def lconf(self, lang: str) -> dict:
        return self.config["languages"][lang]

    def prefix(self, lang: str) -> str:
        p = (self.lconf(lang).get("prefix") or "").strip("/")
        return f"/{p}" if p else ""

    def path_home(self, lang: str) -> str:
        return self.prefix(lang) + "/"

    def path_recipes(self, lang: str) -> str:
        return f"{self.prefix(lang)}/{self.lconf(lang)['paths']['recipes']}/"

    def path_recipe(self, lang: str, slug: str) -> str:
        return f"{self.path_recipes(lang)}{slug}/"

    def path_category(self, lang: str, key: str) -> str:
        return f"{self.prefix(lang)}/{self.lconf(lang)['paths']['category']}/{self.categories[key]['slug'][lang]}/"

    def path_feed(self, lang: str) -> str:
        return f"{self.prefix(lang)}/feed.xml"

    def url(self, path: str) -> str:
        return self.base_path + path

    def absolute(self, path: str) -> str:
        return self.origin + self.url(path)

    def asset(self, path: str) -> str:
        if path not in self.asset_versions:
            source = STATIC_DIR / path.lstrip("/")
            self.asset_versions[path] = hashlib.sha1(source.read_bytes()).hexdigest()[:8] if source.exists() else "0"
        return f"{self.url(path)}?v={self.asset_versions[path]}"

    # metinler
    def t(self, lang: str, key: str, **values) -> str:
        text = self.strings.get(lang, {}).get(key)
        if text is None:
            self.report.warn(f"strings.yml: '{key}' metni '{lang}' dilinde yok")
            text = self.strings.get(self.default_lang, {}).get(key, key)
        return str(text).format(**values) if values else str(text)

    def minutes(self, lang: str, value: int) -> str:
        hours, mins = divmod(int(value or 0), 60)
        h, m = self.t(lang, "hr"), self.t(lang, "min")
        if hours and mins:
            return f"{hours} {h} {mins} {m}"
        return f"{hours} {h}" if hours else f"{mins} {m}"

    # içerik
    def resolve_category(self, value) -> str | None:
        return self.category_lookup.get(slugify(str(value))) if value else None

    def find_cover(self, folder: Path, name) -> Path | None:
        if name:
            candidate = folder / str(name)
            if candidate.is_file():
                return candidate
            self.report.error(f"{rel(folder)}: 'image: {name}' yazıyor ama bu dosya klasörde yok")
            return None
        for stem in COVER_STEMS:
            for ext in IMAGE_EXTS:
                for candidate in (folder / f"{stem}{ext}", folder / f"{stem}{ext.upper()}"):
                    if candidate.is_file():
                        return candidate
        return None

    def image_view(self, info: dict, slug: str) -> dict:
        base = f"/media/{slug}/"
        variants = info["variants"]
        main = next((v for v in variants if v["w"] >= 960), variants[-1])
        return {
            "src": self.url(base + main["file"]),
            "srcset": ", ".join(f"{self.url(base + v['file'])} {v['w']}w" for v in variants),
            "w": main["w"],
            "h": main["h"],
            "og": self.absolute(base + info["og"]),
            "large": self.absolute(base + variants[-1]["file"]),
        }

    def rewrite_images(self, fragment: str, folder: Path, slug: str) -> str:
        """Tarif metnindeki ![...](adim1.jpg) görsellerini işlenmiş WebP sürümleriyle değiştirir."""

        def swap(match: re.Match) -> str:
            src = match.group(2)
            if re.match(r"^(?:[a-z]+:|//|/)", src):
                return match.group(0)
            source = folder / src
            if not source.is_file():
                self.report.error(f"{rel(folder)}: metindeki görsel bulunamadı: {src}")
                return match.group(0)
            view = self.image_view(self.media.process(source, slug), slug)
            return (f'<img{match.group(1)} src="{view["src"]}" srcset="{view["srcset"]}" '
                    f'sizes="(min-width: 960px) 640px, 100vw" width="{view["w"]}" height="{view["h"]}" '
                    f'loading="lazy" decoding="async"{match.group(3)}>')

        return IMG_TAG.sub(swap, fragment)

    def shared_values(self, slug: str, sources: dict) -> dict:
        shared: dict[str, dict] = {}
        for key in SHARED_FIELDS:
            values = {lang: meta.get(key) for lang, (meta, _) in sources.items()
                      if meta.get(key) not in (None, "", [])}
            if not values:
                continue
            if len({json.dumps(v, sort_keys=True, default=str) for v in values.values()}) > 1:
                self.report.warn(f"recipes/{slug}: '{key}' iki dilde farklı yazılmış {values}; her dil kendi değerini kullanıyor")
            shared[key] = values
        return shared

    def load_recipes(self) -> dict[str, list[dict]]:
        by_lang: dict[str, list[dict]] = {lang: [] for lang in self.langs}
        if not RECIPES_DIR.exists():
            return by_lang
        for folder in sorted(RECIPES_DIR.iterdir()):
            if not folder.is_dir() or folder.name.startswith(("_", ".")):
                continue
            slug = folder.name
            if slug != slugify(slug):
                self.report.error(f"recipes/{slug}: klasör adı yalnızca küçük harf, rakam ve tire içermeli (örnek: {slugify(slug)})")
                continue
            sources = {}
            for lang in self.langs:
                path = folder / f"{lang}.md"
                if path.exists():
                    parsed = read_markdown_file(path, self.report)
                    if parsed:
                        sources[lang] = parsed
            if not sources:
                if not any((folder / f"{lang}.md").exists() for lang in self.langs):
                    self.report.warn(f"recipes/{slug}: içinde {' / '.join(l + '.md' for l in self.langs)} yok, atlandı")
                continue
            shared = self.shared_values(slug, sources)
            if any(shared.get("draft", {}).values()) and not self.drafts:
                continue
            missing = [lang for lang in self.langs if lang not in sources]
            if missing:
                self.report.warn(f"recipes/{slug}: {', '.join(missing)} çevirisi yok; tarif yalnız {', '.join(sources)} sürümde yayında")
            cover_names = {str(v) for v in shared.get("image", {}).values()}
            cover = self.find_cover(folder, next(iter(cover_names), None))
            cover_info = None
            if cover:
                try:
                    cover_info = self.media.process(cover, slug)
                except Exception as exc:  # bozuk ya da desteklenmeyen dosya (ör. HEIC)
                    self.report.error(f"{rel(cover)}: görsel açılamadı ({exc}). JPG ya da PNG kullanın.")
                if has_gps(cover):
                    self.report.warn(f"{rel(cover)}: fotoğrafta konum (GPS) bilgisi var ve depo herkese açık; "
                                     "Tarif Paneli'nden yüklerseniz konum silinir.")
            for lang, (meta, body) in sources.items():
                recipe = self.make_recipe(slug, lang, meta, body, shared, sources, folder, cover_info)
                if recipe:
                    by_lang[lang].append(recipe)
        present = {(r["lang"], r["slug"]) for items in by_lang.values() for r in items}
        for items in by_lang.values():
            items.sort(key=lambda r: (-r["date_obj"].toordinal(), fold(r["title"])))
            for r in items:
                r["alternates"] = {lang: self.path_recipe(lang, r["slug"]) for lang in self.langs
                                   if (lang, r["slug"]) in present}
        return by_lang

    def make_recipe(self, slug, lang, meta, body, shared, sources, folder, cover_info) -> dict | None:
        where = f"recipes/{slug}/{lang}.md"

        def get(key):
            values = shared.get(key)
            if not values:
                return None
            return values.get(lang, next(iter(values.values())))

        title = meta.get("title") or next((m.get("title") for m, _ in sources.values() if m.get("title")), None)
        if not title:
            self.report.error(f"{where}: 'title' (tarif adı) eksik")
            return None
        cat_key = self.resolve_category(get("category"))
        if not cat_key:
            self.report.error(f"{where}: 'category' eksik ya da tanınmadı ({get('category')!r}). "
                              f"Geçerli değerler: {', '.join(self.categories)}")
            return None
        numbers = {}
        for key in ("prep", "cook", "rest", "serves"):
            value = get(key)
            try:
                numbers[key] = int(value) if value not in (None, "") else 0
            except (TypeError, ValueError):
                self.report.error(f"{where}: '{key}' tam sayı olmalı (dakika ya da kişi sayısı), şu an: {value!r}")
                return None
        difficulty = DIFFICULTY.get(fold(get("difficulty") or ""))
        if get("difficulty") and not difficulty:
            self.report.warn(f"{where}: 'difficulty' kolay / orta / zor (easy / medium / hard) olmalı")
        tags = []
        raw_tags = get("tags") or []
        for tag in raw_tags if isinstance(raw_tags, list) else [raw_tags]:
            key = TAGS.get(fold(str(tag)))
            if key and key not in tags:
                tags.append(key)
            elif not key:
                self.report.warn(f"{where}: bilinmeyen etiket '{tag}' (vejetaryen / vegan kullanılabilir)")
        if "vegan" in tags and "vegetarian" in tags:
            tags.remove("vegetarian")
        date = get("date") or dt.date.today()
        if isinstance(date, dt.datetime):
            date = date.date()
        if isinstance(date, str):
            try:
                date = dt.date.fromisoformat(date.strip())
            except ValueError:
                self.report.error(f"{where}: 'date' YYYY-AA-GG biçiminde olmalı, şu an: {date!r}")
                return None

        intro_md, sections = split_sections(body)
        fix = lambda fragment: self.rewrite_images(fragment, folder, slug)
        intro_html = fix(md_to_html(intro_md))
        ingredients_html, ingredients, method_html, steps, tips_html, extras = "", [], "", [], "", []
        for section_title, key, text in sections:
            rendered = fix(md_to_html(text))
            if key == "ingredients":
                part, items = build_ingredients(rendered)
                ingredients_html += part
                ingredients += items
            elif key == "method":
                part, items = build_method(rendered)
                method_html += part
                steps += items
            elif key == "tips":
                tips_html += rendered
            else:
                extras.append({"title": section_title, "html": Markup(rendered)})
        if not ingredients:
            self.report.warn(f"{where}: '## Malzemeler' (EN: '## Ingredients') listesi bulunamadı")
        if not steps:
            self.report.warn(f"{where}: '## Hazırlanışı' (EN: '## Method') adımları bulunamadı")

        description = str(meta.get("description") or "").strip() or truncate(plain(intro_html), 155)
        if len(description) > 160:
            self.report.warn(f"{where}: 'description' {len(description)} karakter; 160'ı geçmesin (Google keser)")

        category = self.category_view(lang, cat_key)
        path = self.path_recipe(lang, slug)
        subtitle = str(meta.get("subtitle") or "").strip()
        recipe = {
            "slug": slug,
            "lang": lang,
            "title": str(title).strip(),
            "subtitle": subtitle,
            "pronunciation": str(meta.get("pronunciation") or "").strip(),
            "description": description,
            "category": category,
            "cat_key": cat_key,
            **numbers,
            "total": numbers["prep"] + numbers["cook"] + numbers["rest"],
            "active": numbers["prep"] + numbers["cook"],
            "yield_text": str(meta.get("yield") or "").strip(),
            "difficulty": difficulty,
            "tags": tags,
            "date": date.isoformat(),
            "date_obj": date,
            "image": self.image_view(cover_info, slug) if cover_info else None,
            "intro_html": Markup(intro_html),
            "ingredients_html": Markup(ingredients_html),
            "ingredients": ingredients,
            "method_html": Markup(method_html),
            "steps": steps,
            "tips_html": Markup(tips_html),
            "extras": extras,
            "draft": bool(get("draft")),
            "path": path,
            "url": self.url(path),
        }
        recipe["search"] = fold(" ".join([recipe["title"], subtitle, description, category["name"], " ".join(ingredients)]))
        return recipe

    def category_view(self, lang: str, key: str, count: int = 0) -> dict:
        cat = self.categories[key]
        path = self.path_category(lang, key)
        return {
            "key": key,
            "name": cat["name"][lang],
            "motif": cat["motif"],
            "motif_name": cat["motif_name"][lang],
            "meaning": cat["meaning"][lang],
            "color": cat["color"],
            "schema": cat.get("schema", ""),
            "path": path,
            "url": self.url(path),
            "count": count,
        }

    def load_pages(self) -> dict[str, list[dict]]:
        pages: dict[str, list[dict]] = {lang: [] for lang in self.langs}
        if not PAGES_DIR.exists():
            return pages
        for folder in sorted(p for p in PAGES_DIR.iterdir() if p.is_dir()):
            for lang in self.langs:
                source = folder / f"{lang}.md"
                if not source.exists():
                    continue
                parsed = read_markdown_file(source, self.report)
                if not parsed:
                    continue
                meta, body = parsed
                path = f"{self.prefix(lang)}/{meta.get('slug') or folder.name}/"
                pages[lang].append({
                    "key": folder.name,
                    "lang": lang,
                    "title": str(meta.get("title") or folder.name),
                    "description": str(meta.get("description") or ""),
                    "template": str(meta.get("template") or "page"),
                    "html": Markup(md_to_html(body)),
                    "path": path,
                    "url": self.url(path),
                })
        return pages

    # sayfa üretimi
    def write(self, path: str, content: str) -> None:
        target = self.out / path.lstrip("/")
        if path.endswith("/"):
            target = target / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    def render(self, template: str, path: str, context: dict) -> None:
        self.write(path, self.env.get_template(template).render(**context))

    def page_meta(self, lang, path, title, description, alternates, section, og_type="website", og_image=None,
                  title_full=None) -> dict:
        switch = {}
        for other in self.langs:
            if other != lang:
                switch[other] = self.url(alternates.get(other) or self.path_home(other))
        if section != "404":
            self.sitemap.append((path, alternates))
        return {
            "title": title,
            "title_full": title_full or f"{title} · {self.config['title']}",
            "description": description,
            "canonical": self.absolute(path),
            "alternates": {code: self.absolute(p) for code, p in alternates.items()} if len(alternates) > 1 else {},
            "switch": switch,
            "section": section,
            "og_type": og_type,
            "og_image": og_image or self.absolute(f"/img/og-{lang}.jpg"),
        }

    def recipe_jsonld(self, r: dict, lang: str) -> Markup:
        data = {
            "@context": "https://schema.org",
            "@type": "Recipe",
            "name": f"{r['title']} ({r['subtitle']})" if r["subtitle"] else r["title"],
            "description": r["description"],
            "author": {"@type": "Organization", "name": self.config.get("author", self.config["title"]),
                       "url": self.absolute("/")},
            "datePublished": r["date"],
            "inLanguage": lang,
            "url": self.absolute(r["path"]),
            "recipeCategory": r["category"]["name"],
            "recipeCuisine": self.t(lang, "cuisine"),
            "keywords": ", ".join(filter(None, [r["title"], r["subtitle"], r["category"]["name"], self.t(lang, "cuisine")])),
            "recipeYield": r["yield_text"] or self.t(lang, "yield_servings", n=r["serves"]) if r["serves"] else r["yield_text"],
            "recipeIngredient": r["ingredients"],
            "recipeInstructions": [{"@type": "HowToStep", "position": i, "text": s} for i, s in enumerate(r["steps"], 1)],
        }
        for key, field in (("prep", "prepTime"), ("cook", "cookTime"), ("total", "totalTime")):
            if r[key]:
                data[field] = iso_duration(r[key])
        if r["image"]:
            data["image"] = [r["image"]["og"], r["image"]["large"]]
        if "vegan" in r["tags"]:
            data["suitableForDiet"] = "https://schema.org/VeganDiet"
        elif "vegetarian" in r["tags"]:
            data["suitableForDiet"] = "https://schema.org/VegetarianDiet"
        crumbs = {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": self.t(lang, "nav_recipes"),
                 "item": self.absolute(self.path_recipes(lang))},
                {"@type": "ListItem", "position": 2, "name": r["category"]["name"],
                 "item": self.absolute(r["category"]["path"])},
                {"@type": "ListItem", "position": 3, "name": r["title"]},
            ],
        }
        payload = json.dumps([data, crumbs], ensure_ascii=False, indent=1)
        return Markup(payload.replace("</", "<\\/"))

    def build(self) -> Report:
        started = time.time()
        clean_stale_outputs()
        # Her üretim kendi geçici klasörüne yazar: aynı anda çalışan iki süreç (panel + serve) birbirini bozmaz
        tmp = ROOT / f"_site.tmp-{os.getpid()}-{time.time_ns()}"
        shutil.copytree(STATIC_DIR, tmp)
        self.out = tmp

        recipes = self.load_recipes()
        pages = self.load_pages()
        page_index = {(p["key"], p["lang"]): p for items in pages.values() for p in items}

        # kategori sayımları ve hangi dilde hangi kategori sayfası var
        counts = {lang: Counter(r["cat_key"] for r in recipes[lang]) for lang in self.langs}
        for lang in self.langs:
            for r in recipes[lang]:
                r["category"]["count"] = counts[lang][r["cat_key"]]

        for lang in self.langs:
            others = [{"lang": o, "conf": self.lconf(o)} for o in self.langs if o != lang]
            all_categories = [self.category_view(lang, key, counts[lang][key]) for key in self.categories]
            categories = [c for c in all_categories if c["count"]]
            about = page_index.get(("about", lang))
            base = {
                "lang": lang,
                "L": self.lconf(lang),
                "others": others,
                "t": (lambda key, _lang=lang, **kw: self.t(_lang, key, **kw)),
                "fmt_time": (lambda m, _lang=lang: self.minutes(_lang, m)),
                "count_label": (lambda n, _lang=lang: self.t(_lang, "recipe_one" if n == 1 else "recipe_other", n=n)),
                "home_url": self.url(self.path_home(lang)),
                "recipes_url": self.url(self.path_recipes(lang)),
                "about_url": about["url"] if about else None,
                "feed_url": self.url(self.path_feed(lang)),
                "categories": categories,
                "all_categories": all_categories,
            }

            # ana sayfa
            home_alt = {l: self.path_home(l) for l in self.langs}
            self.render("home.html", self.path_home(lang), {
                **base,
                "page": self.page_meta(lang, self.path_home(lang), self.config["title"], self.t(lang, "home_description"),
                                       home_alt, "home", title_full=self.t(lang, "home_title")),
                "latest": recipes[lang][:6],
            })

            # tüm tarifler
            list_alt = {l: self.path_recipes(l) for l in self.langs}
            self.render("recipes.html", self.path_recipes(lang), {
                **base,
                "page": self.page_meta(lang, self.path_recipes(lang), self.t(lang, "all_recipes"),
                                       self.t(lang, "recipes_lead"), list_alt, "recipes"),
                "recipes": recipes[lang],
                "cat": None,
            })

            # kategoriler
            for cat in categories:
                alt = {l: self.path_category(l, cat["key"]) for l in self.langs if counts[l][cat["key"]]}
                self.render("recipes.html", cat["path"], {
                    **base,
                    "page": self.page_meta(lang, cat["path"], cat["name"], cat["meaning"], alt, "category"),
                    "recipes": [r for r in recipes[lang] if r["cat_key"] == cat["key"]],
                    "cat": cat,
                })

            # tarifler
            for r in recipes[lang]:
                same = [x for x in recipes[lang] if x["cat_key"] == r["cat_key"] and x["slug"] != r["slug"]]
                rest = [x for x in recipes[lang] if x["cat_key"] != r["cat_key"]]
                title = f"{r['title']} ({r['subtitle']})" if r["subtitle"] else r["title"]
                self.render("recipe.html", r["path"], {
                    **base,
                    "page": self.page_meta(lang, r["path"], title, r["description"], r["alternates"], "recipe",
                                           og_type="article", og_image=r["image"]["og"] if r["image"] else None),
                    "r": r,
                    "related": (same + rest)[:3],
                    "related_same": bool(same),
                    "jsonld": self.recipe_jsonld(r, lang),
                })

            # sabit sayfalar (Hakkında)
            for p in pages[lang]:
                alt = {l: page_index[(p["key"], l)]["path"] for l in self.langs if (p["key"], l) in page_index}
                self.render(f"{p['template']}.html", p["path"], {
                    **base,
                    "page": self.page_meta(lang, p["path"], p["title"], p["description"], alt, p["key"]),
                    "p": p,
                })

            # RSS
            self.write(self.path_feed(lang), self.feed(lang, recipes[lang]))

            if lang == self.default_lang:
                self.render("404.html", "/404.html", {
                    **base,
                    "page": self.page_meta(lang, "/404.html", self.t(lang, "not_found_title"),
                                           self.t(lang, "not_found_text"), {}, "404"),
                    "tr_home": self.url(self.path_home("tr")) if "tr" in self.langs else None,
                })

        self.media.copy_to(self.out)
        self.write("/sitemap.xml", self.sitemap_xml())
        self.write("/robots.txt", f"User-agent: *\nAllow: /\n\nSitemap: {self.absolute('/sitemap.xml')}\n")
        if self.config.get("domain"):
            self.write("/CNAME", self.config["domain"] + "\n")
        self.write("/.nojekyll", "")

        swap_output(tmp)
        self.out = OUT
        self.stats = {lang: len(recipes[lang]) for lang in self.langs}
        self.elapsed = time.time() - started
        return self.report

    def feed(self, lang: str, recipes: list[dict]) -> str:
        items = []
        for r in recipes[:30]:
            title = f"{r['title']} — {r['subtitle']}" if r["subtitle"] else r["title"]
            moment = dt.datetime.combine(r["date_obj"], dt.time(9, 0), tzinfo=dt.timezone.utc)
            items.append(
                "<item>"
                f"<title>{xml_escape(title)}</title>"
                f"<link>{xml_escape(self.absolute(r['path']))}</link>"
                f"<guid isPermaLink=\"true\">{xml_escape(self.absolute(r['path']))}</guid>"
                f"<pubDate>{email.utils.format_datetime(moment)}</pubDate>"
                f"<category>{xml_escape(r['category']['name'])}</category>"
                f"<description>{xml_escape(r['description'])}</description>"
                "</item>")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
            f"<title>{xml_escape(self.config['title'])}</title>"
            f"<link>{xml_escape(self.absolute(self.path_home(lang)))}</link>"
            f"<description>{xml_escape(self.t(lang, 'tagline'))}</description>"
            f"<language>{lang}</language>"
            f'<atom:link href="{xml_escape(self.absolute(self.path_feed(lang)))}" rel="self" type="application/rss+xml"/>'
            + "".join(items) + "</channel></rss>\n")

    def sitemap_xml(self) -> str:
        rows = []
        for path, alternates in self.sitemap:
            links = "".join(
                f'<xhtml:link rel="alternate" hreflang="{code}" href="{xml_escape(self.absolute(p))}"/>'
                for code, p in alternates.items()) if len(alternates) > 1 else ""
            rows.append(f"<url><loc>{xml_escape(self.absolute(path))}</loc>{links}</url>")
        return ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
                'xmlns:xhtml="http://www.w3.org/1999/xhtml">\n' + "\n".join(rows) + "\n</urlset>\n")


def swap_output(new: Path) -> None:
    """Yeni çıktıyı tek hamlede _site'ın yerine koyar (sunucu hiçbir an yarım klasör görmez)."""
    trash = []
    for attempt in range(10):
        old = ROOT / f"_site.old-{os.getpid()}-{time.time_ns()}"
        try:
            if OUT.exists():
                OUT.rename(old)
                trash.append(old)
            new.rename(OUT)
            break
        except OSError:  # başka bir süreç tam o anda değiştirdi; yeniden dene
            time.sleep(0.05)
    for path in trash:
        shutil.rmtree(path, ignore_errors=True)
    if new.exists():
        shutil.rmtree(new, ignore_errors=True)


def clean_stale_outputs(max_age: int = 600) -> None:
    """Yarıda kalmış eski üretim klasörlerini temizler."""
    now = time.time()
    for path in [*ROOT.glob("_site.tmp*"), *ROOT.glob("_site.old-*")]:
        try:
            if path.is_dir() and now - path.stat().st_mtime > max_age:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


# ── komutlar ───────────────────────────────────────────────────────────────────
def build_once(drafts: bool = False) -> bool:
    builder = SiteBuilder(drafts=drafts)
    try:
        report = builder.build()
    except Exception as exc:
        print(f"✗ Site üretilemedi: {exc}", file=sys.stderr)
        raise
    for message in report.warnings:
        print(f"  ! {message}")
    for message in report.errors:
        print(f"  ✗ {message}", file=sys.stderr)
    counts = ", ".join(f"{n} tarif ({lang})" for lang, n in builder.stats.items())
    status = "✗ HATALI" if report.errors else "✓"
    print(f"{status} {counts} → _site/  ({builder.elapsed:.1f} sn)")
    return not report.errors


def new_recipe(name: str) -> None:
    slug = slugify(name)
    if not slug:
        sys.exit('Tarif adı gerekli:  python3 build.py yeni "Karnıyarık"')
    target = RECIPES_DIR / slug
    if target.exists():
        sys.exit(f"Bu klasör zaten var: recipes/{slug}/")
    target.mkdir(parents=True)
    today = dt.date.today().isoformat()
    for template in sorted((RECIPES_DIR / "_sablon").glob("*.md")):
        text = template.read_text(encoding="utf-8").replace("Tarifin Adı", name)
        text = re.sub(r"(?m)^date: .*$", f"date: {today}", text)
        (target / template.name).write_text(text, encoding="utf-8")
    print(f"✓ recipes/{slug}/ hazır — tr.md ve en.md dosyalarını doldurun, fotoğrafı kapak.jpg adıyla ekleyin.")


WATCHED = ("recipes", "pages", "templates", "static", "site.yml", "strings.yml")


def snapshot() -> dict[str, int]:
    state = {}
    for name in WATCHED:
        path = ROOT / name
        files = [path] if path.is_file() else (path.rglob("*") if path.exists() else [])
        for item in files:
            if item.is_file() and not item.name.startswith("."):
                state[str(item)] = item.stat().st_mtime_ns
    return state


def serve() -> None:
    build_once(drafts=True)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(OUT), **kwargs)

        def log_message(self, *args):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def send_error(self, code, message=None, explain=None):
            page = OUT / "404.html"
            if code == 404 and page.exists():
                body = page.read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)
            else:
                super().send_error(code, message, explain)

    def watch() -> None:
        last = snapshot()
        while True:
            time.sleep(0.7)
            current = snapshot()
            if current != last:
                last = current
                try:
                    build_once(drafts=True)
                except Exception as exc:  # şablon hatası vb. — sunucu çalışmaya devam etsin
                    print(f"✗ {exc}", file=sys.stderr)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=watch, daemon=True).start()
    print(f"→ http://localhost:{PORT}/   (kaydettikçe yenilenir · durdurmak için Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


def main(argv: list[str]) -> None:
    sys.stdout.reconfigure(line_buffering=True)
    args = [a for a in argv if not a.startswith("--")]
    command = args[0] if args else "build"
    if command in ("yeni", "new"):
        new_recipe(" ".join(args[1:]))
    elif command in ("panel", "yonet"):
        import panel
        panel.main(argv[1:])
    elif command == "serve":
        serve()
    elif command == "build":
        sys.exit(0 if build_once(drafts="--drafts" in argv) else 1)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
