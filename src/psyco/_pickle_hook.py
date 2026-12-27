"""Install on the first normal stdlib pickle import after importing psyco."""
import sys
from _frozen_importlib_external import PathFinder, SourceFileLoader


class _Loader(SourceFileLoader):
    def exec_module(self, module):
        super().exec_module(module)
        _remove()
        if "psyco.pickle" not in sys.modules:
            from . import pickle
            pickle.install()
        module.__loader__ = module.__spec__.loader = SourceFileLoader(self.name, self.path)


class _Finder:
    @staticmethod
    def find_spec(fullname, path=None, target=None):
        if fullname != "pickle":
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if spec is None or type(spec.loader) is not SourceFileLoader:
            return None
        # Leave project-local pickle.py and third-party loaders alone.
        stdlib = getattr(sys, "_stdlib_dir", None)
        if not stdlib:
            import os
            stdlib = os.path.dirname(os.__file__)
        if spec.origin != stdlib + "/pickle.py":
            return None
        spec.loader = _Loader(fullname, spec.origin)
        return spec


def _remove():
    if _Finder in sys.meta_path:
        sys.meta_path.remove(_Finder)


def activate():
    if "pickle" in sys.modules:
        module = sys.modules["pickle"]
        if (module is not None and hasattr(module, "dumps") and
                hasattr(module, "loads") and hasattr(module, "__all__")):
            from . import pickle
            pickle.install()
    elif PathFinder in sys.meta_path and _Finder not in sys.meta_path:
        sys.meta_path.insert(sys.meta_path.index(PathFinder), _Finder)
