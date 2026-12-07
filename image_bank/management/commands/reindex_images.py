"""Re-embed KnowledgeImage rows into the `image_bank` Chroma collection.

The web buttons in image_bank/views.py do the same work inside one request,
which cannot finish for a few hundred images: CLIP runs on CPU at roughly a
second each, so 526 images is about ten minutes and the request times out
first. Run this instead.

    python manage.py reindex_images                      # everything missing
    python manage.py reindex_images --catalogue rice-kb   # one catalogue
    python manage.py reindex_images --all                 # re-embed even those present
"""
from django.core.management.base import BaseCommand, CommandError

from image_bank.models import KnowledgeImage
from image_bank.services import image_vector_store as vs


class Command(BaseCommand):
    help = "Re-embed knowledge images into the image_bank vector collection."

    def add_arguments(self, parser):
        parser.add_argument("--catalogue", default="", help="Catalogue slug; omit for all.")
        parser.add_argument(
            "--all",
            action="store_true",
            help="Re-embed every image, not only those missing from the collection.",
        )

    def handle(self, *args, **options):
        qs = KnowledgeImage.objects.select_related("group", "catalogue")
        if options["catalogue"]:
            qs = qs.filter(catalogue__slug=options["catalogue"])
            if not qs.exists():
                raise CommandError(
                    f"No images for catalogue '{options['catalogue']}'."
                )

        coll = vs._collection()
        if not options["all"]:
            # Skip what is already embedded, so an interrupted run resumes
            # instead of starting over — ten minutes of CPU is worth keeping.
            present = set(coll.get(include=[])["ids"])
            keep = [ki.pk for ki in qs if f"ki:{ki.pk}" not in present]
            qs = qs.filter(pk__in=keep)

        total = qs.count()
        if not total:
            self.stdout.write("Nothing to do: every image is already embedded.")
            return

        self.stdout.write(f"Embedding {total} image(s). CLIP runs on CPU; expect ~1s each.")

        def report(ki, done, failures):
            n = done + len(failures)
            if n % 25 == 0 or n == total:
                self.stdout.write(f"  {n}/{total} ({len(failures)} failed)")

        indexed, failures = vs.reindex(qs.iterator(), on_progress=report)

        for pk, err in failures[:10]:
            self.stderr.write(f"  image {pk}: {err}")
        if len(failures) > 10:
            self.stderr.write(f"  ... and {len(failures) - 10} more")

        self.stdout.write(f"Collection now holds {coll.count()} vector(s).")

        # A run that indexed nothing is a failure, whatever it managed to log.
        if failures and not indexed:
            raise CommandError(f"All {len(failures)} image(s) failed to index.")
        if failures:
            self.stdout.write(
                self.style.WARNING(f"Indexed {indexed}, failed {len(failures)}.")
            )
        else:
            self.stdout.write(self.style.SUCCESS(f"Indexed {indexed} image(s)."))
