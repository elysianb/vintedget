
import argparse
import json
import re
import time
import html
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright


# ============================================================
# CONFIGURATION
# ============================================================

FIREFOX_PROFILE = (
    r"C:\Users\Nico\AppData\Local\Mozilla\Firefox"
    r"\Profiles\ddv0rlaf.defaultOpen"
)

DEFAULT_OUTPUT = "downloads"
PAGE_WAIT = 4
TIMEOUT = 60000
MAX_PHOTOS = 30


# ============================================================
# UTILITAIRES
# ============================================================

def item_id(url):
    match = re.search(r"/items/(\d+)", url)
    return match.group(1) if match else "unknown"


def clean_name(value):
    """Supprime tous les caractères non alphanumériques."""
    return "".join(c for c in str(value or "") if c.isalnum())


def clean_url(value):
    """Nettoie une URL issue du fichier batch."""

    value = value.strip()

    # Supprime les caractères d'échappement superflus.
    value = re.sub(r"\\([.:/])", r"\1", value)

    return value


def safe_directory_name(value):
    """Nettoie un nom de répertoire en conservant son arborescence."""

    parts = re.split(r"[/\\]", value.strip())

    clean_parts = []

    for part in parts:
        part = part.strip()

        if not part or part in (".", ".."):
            continue

        # Caractères interdits sous Windows.
        part = re.sub(r'[<>:"|?*\x00-\x1f]', "_", part)

        clean_parts.append(part)

    return Path(*clean_parts) if clean_parts else Path("Sans_categorie")


def get_metadata_value(page, itemprop):
    """Récupère la marque ou la taille depuis le HTML."""

    if itemprop == "name":
        selector = 'span[itemprop="name"]'

    elif itemprop == "size":
        selector = 'div[itemprop="size"] span'

    else:
        return ""

    try:
        element = page.locator(selector).first

        if element.count():
            return element.inner_text(timeout=3000).strip()

    except Exception:
        pass

    return ""


def get_metadata(page, url):
    return {
        "id": item_id(url),
        "url": url,
        "title": page.title(),
        "brand": get_metadata_value(page, "name"),
        "size": get_metadata_value(page, "size"),
        "description": None,
    }


# ============================================================
# EXTRACTION DES PHOTOS
# ============================================================

def image_id(url):
    match = re.search(r"/t/([^/]+)/", url)
    return match.group(1) if match else None


def image_resolution(url):
    match = re.search(r"/(\d+)x(\d+)/", url)

    if match:
        return int(match.group(1)) * int(match.group(2))

    # Les URL sans dimensions explicites sont prioritaires.
    return 10**12


def extract_photos(page_html):
    """Récupère les photos et conserve leur meilleure résolution."""

    page_html = (
        page_html
        .replace(r"\/", "/")
        .replace(r"\u0026", "&")
    )

    page_html = html.unescape(page_html)

    known_ids = set(re.findall(
        r'data-photoid=["\']([^"\']+)',
        page_html,
        re.I
    ))

    urls = re.findall(
        r'https?://images\d*\.vinted\.net/[^"\'\s<>\\]+',
        page_html,
        re.I
    )

    photos = {}

    for url in urls:

        url = url.rstrip("),;")
        photo_id = image_id(url)

        if not photo_id:
            continue

        if known_ids and photo_id not in known_ids:
            continue

        resolution = image_resolution(url)

        if (
            photo_id not in photos
            or resolution > photos[photo_id]["resolution"]
        ):
            photos[photo_id] = {
                "id": photo_id,
                "url": url,
                "resolution": resolution,
            }

    return list(photos.values())


# ============================================================
# PARCOURS DE LA GALERIE
# ============================================================

def collect_gallery(page):
    """Parcourt la galerie et récupère les différents HTML."""

    snapshots = []

    def save():
        try:
            snapshots.append(page.content())
        except Exception:
            pass

    save()

    print("Recherche des photos...")

    # Chargement des photos présentes dans la page.
    try:
        figures = page.locator("figure[data-photoid]")

        for index in range(figures.count()):
            try:
                figures.nth(index).scroll_into_view_if_needed(
                    timeout=3000
                )
                page.wait_for_timeout(300)
                save()

            except Exception:
                continue

    except Exception:
        pass

    # Ouverture de la galerie.
    try:
        first = page.locator("figure[data-photoid]").first

        if first.count():
            first.click(timeout=3000)
            page.wait_for_timeout(700)
            save()

    except Exception:
        pass

    previous_count = len(
        extract_photos("\n".join(snapshots))
    )

    stagnant = 0

    selectors = [
        'button[aria-label*="Suivant" i]',
        'button[aria-label*="Next" i]',
        '[data-testid*="next"]',
    ]

    # Navigation dans la galerie.
    for _ in range(MAX_PHOTOS):

        moved = False

        for selector in selectors:
            try:
                button = page.locator(selector).first

                if button.count() and button.is_visible():
                    button.click(timeout=1500)
                    moved = True
                    break

            except Exception:
                continue

        if not moved:
            try:
                page.keyboard.press("ArrowRight")
            except Exception:
                break

        page.wait_for_timeout(350)
        save()

        current_count = len(
            extract_photos("\n".join(snapshots))
        )

        if current_count > previous_count:
            print("Photos trouvées :", current_count)
            previous_count = current_count
            stagnant = 0

        else:
            stagnant += 1

        if stagnant >= 3:
            break

    try:
        page.keyboard.press("Escape")
    except Exception:
        pass

    return "\n".join(snapshots)


# ============================================================
# FIREFOX
# ============================================================

def start_browser(playwright):

    profile = Path(FIREFOX_PROFILE)

    if not profile.exists():
        raise RuntimeError(
            f"Profil Firefox introuvable : {profile}"
        )

    print("Démarrage de Firefox...")

    context = playwright.firefox.launch_persistent_context(
        user_data_dir=str(profile),
        headless=False,
        viewport={
            "width": 1400,
            "height": 1000
        },
        accept_downloads=True,
    )

    context.set_default_timeout(TIMEOUT)

    return context


# ============================================================
# CHARGEMENT D'UNE ANNONCE
# ============================================================

def get_item(page, url):

    print("\nOuverture :", url)

    response = page.goto(
        url,
        wait_until="domcontentloaded",
        timeout=TIMEOUT
    )

    if response:
        print("HTTP :", response.status)

    page.wait_for_timeout(PAGE_WAIT * 1000)

    try:
        page.wait_for_load_state(
            "networkidle",
            timeout=10000
        )
    except Exception:
        pass

    return collect_gallery(page)


# ============================================================
# TÉLÉCHARGEMENT ET CONVERSION JPG
# ============================================================

def download_image(context, url, destination):
    """Télécharge et convertit systématiquement l'image en JPG."""

    try:
        response = context.request.get(
            url,
            timeout=TIMEOUT
        )

        if not response.ok:
            print("Erreur HTTP :", response.status)
            return False

        content = response.body()

        if not content:
            print("Image vide :", url)
            return False

        image = Image.open(BytesIO(content))
        image = image.convert("RGB")

        destination.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        image.save(
            destination,
            format="JPEG",
            quality=95,
            optimize=True
        )

        print("Téléchargée :", destination.name)

        return True

    except Exception as error:
        print("Erreur téléchargement :", error)
        return False


# ============================================================
# SAUVEGARDE JSON
# ============================================================

def save_json(data, destination):

    with open(
        destination,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=4
        )


# ============================================================
# SAUVEGARDE HTML
# ============================================================

def save_html(content, destination):

    with open(
        destination,
        "w",
        encoding="utf-8"
    ) as file:

        file.write(content)

    print("HTML sauvegardé :", destination.name)


# ============================================================
# TRAITEMENT D'UNE ANNONCE
# ============================================================

def process_item(context, page, url, output_dir, batch_mode=False):

    article_id = item_id(url)

    print("\n" + "=" * 60)
    print("ANNONCE :", article_id)
    print("=" * 60)

    page_html = get_item(page, url)

    metadata = get_metadata(page, url)
    photos = extract_photos(page_html)

    brand = clean_name(metadata["brand"])
    size = clean_name(metadata["size"])
    size = f"T{size}" if size else ""

    print("Titre :", metadata["title"])
    print("Marque :", brand)
    print("Taille :", size)
    print("Photos trouvées :", len(photos))

    if not photos:
        raise RuntimeError("Aucune photo trouvée.")

    # --------------------------------------------------------
    # DOSSIER DE DESTINATION
    # --------------------------------------------------------

    if batch_mode:
        # En batch : fichiers directement dans le dossier
        # spécifié dans favorites.txt.
        item_dir = output_dir

    else:
        # En individuel : classement par marque.
        item_dir = output_dir / (brand or "Sans_marque")

    item_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # Horodatage commun à tous les fichiers de l'annonce.
    timestamp = datetime.now().strftime(
        "%Y%m%d-%H%M%S"
    )

    # --------------------------------------------------------
    # SAUVEGARDE DU HTML
    # --------------------------------------------------------

    html_filename = (
        f"{timestamp}-"
        f"{article_id}-"
        f"vget-response.html"
    )

    save_html(
        page_html,
        item_dir / html_filename
    )

    # --------------------------------------------------------
    # TÉLÉCHARGEMENT DES PHOTOS
    # --------------------------------------------------------

    downloaded = []

    for photo in photos:

        photo_id = photo["id"]

        filename = (
            f"{timestamp}-"
            f"{article_id}-"
            f"{brand}-"
            f"{size}-"
            f"{photo_id}.jpg"
        )

        destination = item_dir / filename

        if download_image(
            context,
            photo["url"],
            destination
        ):

            downloaded.append({
                "id": photo_id,
                "url": photo["url"],
                "file": filename,
            })

    # --------------------------------------------------------
    # SAUVEGARDE DES INFORMATIONS JSON
    # --------------------------------------------------------

    metadata["brand"] = brand
    metadata["size"] = size
    metadata["photos"] = downloaded
    metadata["photos_found"] = len(photos)
    metadata["photos_downloaded"] = len(downloaded)

    json_filename = (
        f"{timestamp}-"
        f"{article_id}-"
        f"{brand}-"
        f"{size}.json"
    )

    save_json(
        metadata,
        item_dir / json_filename
    )

    print("\nRésultat :")
    print("Photos trouvées :", len(photos))
    print("Photos téléchargées :", len(downloaded))
    print("HTML sauvegardé :", html_filename)
    print("JSON sauvegardé :", json_filename)
    print("Dossier :", item_dir)

    return {
        "id": article_id,
        "title": metadata["title"],
        "brand": brand,
        "size": size,
        "found": len(photos),
        "downloaded": len(downloaded),
        "folder": str(item_dir),
    }


# ============================================================
# LECTURE DU FICHIER BATCH
# ============================================================

def read_batch(filename):

    path = Path(filename)

    if not path.exists():
        raise FileNotFoundError(filename)

    entries = []
    current_directory = None

    with open(
        path,
        encoding="utf-8-sig"
    ) as file:

        for line_number, raw_line in enumerate(file, start=1):

            line = raw_line.strip()

            # Ignorer les lignes vides.
            if not line:
                continue

            # Ignorer les commentaires.
            if line.startswith("#"):
                continue

            # Nouvelle catégorie / nouveau répertoire.
            if line.startswith(":"):

                directory_name = line[1:].strip()

                if not directory_name:
                    raise ValueError(
                        f"Nom de répertoire vide ligne {line_number}"
                    )

                current_directory = safe_directory_name(
                    directory_name
                )

                print(
                    "Répertoire batch :",
                    current_directory
                )

                continue

            # Une URL ne peut pas être traitée sans catégorie.
            if current_directory is None:
                raise ValueError(
                    f"URL sans répertoire défini ligne {line_number} : "
                    f"{line}"
                )

            url = clean_url(line)

            if not re.match(r"^https?://", url, re.I):
                print(
                    f"Ligne ignorée {line_number} : "
                    f"URL invalide : {url}"
                )
                continue

            if not re.search(r"/items/\d+", url):
                print(
                    f"Ligne ignorée {line_number} : "
                    f"URL ne correspondant pas à une annonce Vinted."
                )
                continue

            entries.append({
                "url": url,
                "directory": current_directory,
            })

    if not entries:
        raise ValueError(
            "Aucune URL valide trouvée dans le fichier batch."
        )

    print("\nBATCH CHARGÉ")
    print("Annonces :", len(entries))

    print(
        "Répertoires :",
        len(set(
            str(entry["directory"])
            for entry in entries
        ))
    )

    return entries


# ============================================================
# SAUVEGARDE DU RÉSUMÉ
# ============================================================

def save_summary(results, output_dir):

    filename = output_dir / "vget-summary.txt"

    with open(
        filename,
        "a",
        encoding="utf-8"
    ) as file:

        file.write("\n" + "=" * 60 + "\n")

        file.write(
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            + "\n"
        )

        for result in results:

            file.write(
                f"{result['id']} | "
                f"{result['title']} | "
                f"{result['brand']} | "
                f"{result['size']} | "
                f"{result['downloaded']}/"
                f"{result['found']} photos | "
                f"{result['folder']}\n"
            )


# ============================================================
# PROGRAMME PRINCIPAL
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description="Téléchargement des photos Vinted en JPG."
    )

    parser.add_argument(
        "url",
        nargs="?",
        help="URL d'une annonce"
    )

    parser.add_argument(
        "-b",
        "--batch",
        help="Fichier contenant les URL organisées par répertoire"
    )

    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUTPUT,
        help="Dossier de destination"
    )

    args = parser.parse_args()

    if bool(args.url) == bool(args.batch):
        parser.error(
            "Indique une URL OU un fichier --batch."
        )

    # --------------------------------------------------------
    # CONSTRUCTION DE LA LISTE DES ANNONCES
    # --------------------------------------------------------

    if args.batch:

        entries = read_batch(args.batch)

    else:

        entries = [{
            "url": args.url,
            "directory": Path(""),
        }]

    output_dir = Path(args.output)

    output_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    results = []

    # --------------------------------------------------------
    # NAVIGATEUR
    # --------------------------------------------------------

    with sync_playwright() as playwright:

        context = None

        try:

            context = start_browser(playwright)

            page = (
                context.pages[0]
                if context.pages
                else context.new_page()
            )

            # ------------------------------------------------
            # TRAITEMENT DES ANNONCES
            # ------------------------------------------------

            for index, entry in enumerate(entries, start=1):

                url = entry["url"]
                category_dir = entry["directory"]

                print(
                    f"\nTraitement {index}/{len(entries)}"
                )

                print("Catégorie :", category_dir)
                print("URL :", url)

                # Création du répertoire de catégorie.
                category_output = output_dir / category_dir

                category_output.mkdir(
                    parents=True,
                    exist_ok=True
                )

                try:

                    result = process_item(
                        context,
                        page,
                        url,
                        category_output,
                        batch_mode=bool(args.batch)
                    )

                except Exception as error:

                    print("\nERREUR :", error)

                    result = {
                        "id": item_id(url),
                        "title": "ERREUR",
                        "brand": "",
                        "size": "",
                        "found": 0,
                        "downloaded": 0,
                        "folder": str(category_output),
                    }

                results.append(result)

                if index < len(entries):
                    time.sleep(2)

        finally:

            if context:
                context.close()

    # --------------------------------------------------------
    # RÉSUMÉ
    # --------------------------------------------------------

    save_summary(
        results,
        output_dir
    )

    print("\n" + "=" * 60)
    print("TRAITEMENT TERMINÉ")
    print("=" * 60)

    print("Annonces traitées :", len(results))

    print(
        "Photos téléchargées :",
        sum(r["downloaded"] for r in results)
    )

    print(
        "Résumé :",
        output_dir / "vget-summary.txt"
    )


if __name__ == "__main__":
    main()
