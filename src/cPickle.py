"""Python 3 import alias for the accelerated stdlib pickle module."""
import sys
import pickle
from psyco import pickle as _accelerator

# The first import installs the routes. Respect a later uninstall().
sys.modules[__name__] = pickle
