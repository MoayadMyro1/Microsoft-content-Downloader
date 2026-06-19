"""Main downloader orchestrator."""

import shutil
from pathlib import Path
from typing import Dict, List, Optional
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from .api_client import MSContentAPIClient
from .content_scraper import ContentScraper
from .image_handler import ImageHandler
from .formatters import HTMLFormatter, MarkdownFormatter
from .pdf_formatter import PDFFormatter

console = Console()


class MSContentDownloader:
    """Main downloader class that orchestrates the download process."""

    def __init__(self, config):
        self.config = config
        self.api_client = MSContentAPIClient(config)
        self.content_scraper = ContentScraper(self.api_client)
        self.image_handler = ImageHandler(self.api_client, config)

    # -------------------------
    # COURSE DOWNLOAD
    # -------------------------
    def download_course(self, course_url: str, output_format: str, output_dir: str) -> bool:
        learning_path_uids = self.content_scraper.scrape_course_learning_path_uids(course_url)

        if not learning_path_uids:
            console.print("[red]No learning paths found in this course[/red]")
            return False

        return self._download_course_paths(
            learning_path_uids,
            course_url.rstrip("/").split("/")[-1],
            output_format,
            output_dir
        )

    def download_course_by_uid(self, course_uid: str, output_format: str, output_dir: str) -> bool:
        data = self.api_client.get_catalog(type="courses", uid=course_uid)
        courses = data.get("courses", [])

        if not courses:
            console.print(f"[red]Course not found: {course_uid}[/red]")
            return False

        course = courses[0]
        console.print(f"[green]Found course: {course.get('title')}[/green]")

        study_guide = course.get("study_guide", [])
        learning_path_uids = [
            item["uid"] for item in study_guide if item.get("type") == "learningPath"
        ]

        if not learning_path_uids:
            console.print("[red]No learning paths found in this course[/red]")
            return False

        return self._download_course_paths(
            learning_path_uids,
            course_uid,
            output_format,
            output_dir
        )

    def _download_course_paths(self, learning_path_uids: List[str], course_id: str,
                               output_format: str, output_dir: str) -> bool:

        console.print(f"[green]Found {len(learning_path_uids)} learning paths[/green]")

        course_output_dir = Path(output_dir or self.config.get("storage.output_dir", "./downloads")) / course_id

        success_count = 0

        for i, uid in enumerate(learning_path_uids, 1):
            console.print(f"\n[bold]Processing {i}/{len(learning_path_uids)}: {uid}[/bold]")

            ok = self.download_learning_path(
                learning_path_uid=uid,
                output_format=output_format,
                output_dir=str(course_output_dir)
            )

            if ok:
                success_count += 1

        console.print(f"\n[green]Done: {success_count}/{len(learning_path_uids)} succeeded[/green]")
        return success_count > 0

    # -------------------------
    # LEARNING PATH DOWNLOAD
    # -------------------------
    def download_learning_path(
        self,
        learning_path_uid: str = None,
        learning_path_url: str = None,
        output_format: str = "pdf",
        output_dir: str = None
    ) -> bool:

        if learning_path_url and "/courses/" in learning_path_url:
            return self.download_course(learning_path_url, output_format, output_dir)

        if learning_path_uid:
            learning_path = self.api_client.get_learning_path_by_uid(learning_path_uid)
        elif learning_path_url:
            learning_path = self.api_client.get_learning_path_from_url(learning_path_url)
        else:
            console.print("[red]Provide UID or URL[/red]")
            return False

        if not learning_path:
            return False

        console.print(f"[green]Found: {learning_path.get('title')}[/green]")
        console.print(f"Modules: {learning_path.get('number_of_children', 0)}")
        console.print(f"Duration: {learning_path.get('duration_in_minutes', 0)} minutes")

        modules = self.api_client.get_modules_for_learning_path(learning_path)
        if not modules:
            console.print("[red]No modules found[/red]")
            return False

        units_by_module = self.api_client.get_units_for_modules(modules)

        modules_content = []
        all_images = []

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console
        ) as progress:

            task = progress.add_task("Downloading content...", total=len(modules))

            for module in modules:
                units = units_by_module.get(module["uid"], [])

                if units:
                    module_data = self.content_scraper.scrape_module_content(module, units)
                    modules_content.append(module_data)
                    all_images.extend(module_data.get("images", []))

                progress.advance(task)

        self._process_images(all_images, modules_content, output_dir)
        self._save_output(learning_path, modules_content, output_format, output_dir)

        return True

    # -------------------------
    # MODULE DOWNLOAD
    # -------------------------
    def download_module(self, module_uid: str, output_format: str, output_dir: str) -> bool:
        data = self.api_client.get_catalog(type="modules", uid=module_uid)
        modules = data.get("modules", [])

        if not modules:
            console.print(f"[red]Module not found: {module_uid}[/red]")
            return False

        module = modules[0]

        units_by_module = self.api_client.get_units_for_modules([module])
        units = units_by_module.get(module_uid, [])

        if not units:
            console.print("[red]No units found[/red]")
            return False

        modules_content = []
        all_images = []

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console
        ) as progress:

            task = progress.add_task("Downloading content...", total=1)

            module_data = self.content_scraper.scrape_module_content(module, units)
            modules_content.append(module_data)
            all_images.extend(module_data.get("images", []))

            progress.advance(task)

        self._process_images(all_images, modules_content, output_dir)

        dummy_lp = {
            "uid": module_uid,
            "title": module.get("title"),
            "summary": module.get("summary"),
            "url": module.get("url"),
        }

        self._save_output(dummy_lp, modules_content, output_format, output_dir)
        return True

    # -------------------------
    # IMAGE PROCESSING
    # -------------------------
    def _process_images(self, all_images, modules_content, output_dir):
        if not self.config.get("download.images", True):
            return

        if not all_images:
            return

        output_path = Path(output_dir or self.config.get("storage.output_dir", "./downloads"))

        image_map = self.image_handler.download_images(all_images, output_path)

        for module_data in modules_content:
            for unit in module_data["content"]:
                unit["html"] = self.image_handler.update_html_image_paths(
                    unit["html"],
                    image_map,
                    relative_to=output_path,
                    images_subdir="images"
                )

    # -------------------------
    # OUTPUT
    # -------------------------
    def _save_output(self, learning_path, modules_content, output_format, output_dir):

        base_dir = Path(output_dir or self.config.get("storage.output_dir", "./downloads"))
        base_dir.mkdir(parents=True, exist_ok=True)

        file_name = learning_path.get("uid") or learning_path.get("title", "output")
        file_name = file_name.replace(" ", "_")

        formats = output_format.split(",") if output_format != "all" else ["html", "markdown", "pdf"]

        if "html" in formats:
            HTMLFormatter(self.config).format(learning_path, modules_content, base_dir)

        if "markdown" in formats or "md" in formats:
            MarkdownFormatter(self.config).format(learning_path, modules_content, base_dir)

        if "pdf" in formats:
            PDFFormatter(self.config).format(learning_path, modules_content, base_dir)