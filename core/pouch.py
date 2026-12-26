"""Kese: farklı klasörlerden seçilen dosyaların listesi. Aynı adlı dosyalara numara verir."""
import os

from core.remote_client import local_name


class Pouch:
    def __init__(self, source_path, target_path):
        self._source = source_path
        self._target = target_path
        self.items = {}

    def add(self, items):
        self.items.update(items)

    def remove(self, paths):
        for path in paths:
            self.items.pop(path, None)

    def targets(self, folder):
        used, result = set(), []
        for path, is_dir in self.items.items():
            name = self._source.basename(path)
            if self._target is os.path:
                name = local_name(name)
            stem, ext = (name, "") if is_dir else self._source.splitext(name)
            number = 2
            while name in used:
                name = f"{stem} ({number}){ext}"
                number += 1
            used.add(name)
            result.append((path, self._target.join(folder, name), is_dir))
        return result
