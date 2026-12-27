"""Kese: farklı klasörlerden seçilen dosyaların listesi. Aynı adlı dosyalara numara verir."""
import os

from core.remote_client import local_name, numbered, same_name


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
        local = self._target is os.path
        for path, is_dir in self.items.items():
            name = self._source.basename(path)
            name = numbered(local_name(name), used, is_dir) if local else numbered(name, used, is_dir, str)
            result.append((path, self._target.join(folder, name), is_dir))
        return result
