"""Python 3 import alias for the accelerated stdlib pickle module."""
import sys
import pickle
from psyco import pickle as _accelerator

_accelerator.install()
sys.modules[__name__] = pickle
