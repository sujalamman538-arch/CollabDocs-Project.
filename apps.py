from django.apps import AppConfig


class CollabdocsConfig(AppConfig):
    name = 'collabdocs'

    def ready(self):
        # Importing the module registers the Document signal receivers.
        from collabdocs import signals  # noqa: F401