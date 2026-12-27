"""One-shot loader for the standard library pickle module."""
import sys
from _frozen_importlib_external import PathFinder, SourceFileLoader


class _Loader(SourceFileLoader):
    def exec_module(self, module):
        try:
            super().exec_module(module)
        finally:
            module.__loader__ = module.__spec__.loader = self.original
        if self.finder in sys.meta_path:
            sys.meta_path.remove(self.finder)
        if "psyco.pickle" not in sys.modules:
            from . import pickle
            pickle.install()


def find_pickle(finder, path, target):
    spec = PathFinder.find_spec("pickle", path, target)
    if spec is None or type(spec.loader) is not SourceFileLoader:
        return None
    # Leave project-local pickle.py and third-party loaders alone.
    stdlib = getattr(sys, "_stdlib_dir", None)
    if not stdlib:
        import os
        stdlib = os.path.dirname(os.__file__)
    if spec.origin != stdlib + "/pickle.py":
        return None
    loader = _Loader("pickle", spec.origin)
    loader.original, loader.finder = spec.loader, finder
    spec.loader = loader
    return spec
