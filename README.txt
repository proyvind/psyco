======================================================================
               Psyco, the Python Specializing Compiler
======================================================================


PYTHON 3 PORT (1.7.0a1)
------------------------

Psyco specializes selected Python functions to machine code on Linux.
Build it for the CPython interpreter that will load it, with that
interpreter's development headers and a GNU C11 compiler with GCC-style
assembler and integer overflow builtins. With pip, install and test with

   python3.15 -m pip install .
   python3.15 tests3/test_port.py

For historical CPython releases that ship distutils, use the matching
interpreter instead, for example

   python3.0 setup.py install --user
   python3.0 tests3/test_port.py

Use psyco.proxy(f) to get a separately callable specialization, or
psyco.bind(f) to enable it for existing references to f. psyco.full()
enables automatic selection. psyco.profile(threshold=8) delays selection
until the threshold is reached. psyco._psyco.native_stats() returns the
number of successful compilations and native calls. Whole functions with
supported integer arithmetic, bit operations, comparisons, branches and
loops can run natively. Straight-line float operations include addition,
subtraction, multiplication, division and negation. Other operand types,
integer overflow and unsupported bytecode use the running CPython
interpreter. This also handles generators, async functions, exceptions
and newer syntax such as match statements and template strings.

The regular CPython 3.15 build uses its per-interpreter frame evaluator.
CPython 3.0 through 3.14 and free-threaded 3.15 use a function-call
adapter. Automatic discovery with the adapter sees module-level functions
in the thread that enabled profiling. Use explicit proxies or bindings for
other call sites. Recursive compilation depth, the old compact object
layout and historical profiler tuning options are pending on Python 3.

Validation covered one CPython release in every 3.0 through 3.15 series
on x86_64, plus free-threaded 3.15.2 on x86_64. The compiler and generated
code ran on all of these targets with CPython 3.15.2:

   x86_64, AArch64 (little-endian), ARMv6, ARMv7,
   SPARC32plus (32-bit SPARC V9 ABI), SPARC64,
   MIPS (big-endian o32), MIPS64 (big-endian n64).

x86_64 ran on the host. The remaining targets ran under QEMU user mode.
The original 32-bit i386 Psyco backend belongs to the Python 2 version.

SOURCE HISTORY
--------------

Development takes place on devel. It includes the history of the master,
nfs and py27 branches and the two architecture ports. main is the initial
64-bit port for CPython 2.6.9. python3 adds the Python 3 compiler.
The setup script selects a backend using the running Python version.
The upstream sources are archived at

   https://bitbucket-archive.softwareheritage.org/projects/ar/arigo/psyco.html
   https://github.com/Techcable/psyco

PYTHON 2 PORT (1.6)
-------------------

Psyco specializes Python bytecode at run time. This source distribution
ports Psyco 1.6 to Linux x86-64 (System V AMD64) and little-endian
AArch64 (AAPCS64). The reference interpreter for this port is CPython
2.6.9. The upstream source revision is
91daebe5735a31a050ef14564bcc9eb03f80935b (Techcable/psyco on GitHub).


64-BIT BUILD AND TEST
---------------------

Build with CPython 2.6.9, its development headers and GCC on the target
architecture. The setup script detects the architecture. To install
into that interpreter's per-user package directory, run

   python2.6 setup.py install --user
   python2.6 -c 'import psyco; print psyco._psyco.PROCESSOR'
   python2.6 test/test_native64.py
   (cd test && python2.6 test_base.py)

The processor string is x86_64 or aarch64. native_stats() on
psyco._psyco returns the number of native blocks compiled and the number
of times native blocks were entered. psyco.proxy(), psyco.bind() and
psyco.full() use the same compiler.

The specialization engine emits its stack instructions into writable
data. The 64-bit backend translates these into bounded, cached blocks
of native machine code. Common arithmetic, comparisons, stack operations
and branches run directly on the CPU. Other instructions call compiled
C helpers. The backend flushes the instruction cache and publishes each
code page as read/execute. If executable pages are denied, the same
operation helpers can run the program in the interpreter loop.

Floating-point operations use CPython's C implementation on these
backends. Performance depends on the workload and how often a function
runs. The original i386 backend remains available in this distribution.


QUICK INTRODUCTION
------------------

To install Psyco, do the usual

   python setup.py install

Manually, you can also put the 'psyco' package in your Python search
path, e.g. by copying the subdirectory 'psyco' into the directory
'/usr/lib/python2.x/site-packages' (default path on Linux).

Basic usage is very simple: add

  import psyco
  psyco.full()

to the beginning of your main script. For basic introduction see:

  import psyco
  help(psyco)


DOCUMENTATION AND LATEST VERSIONS
---------------------------------

Home page:

  *  http://psyco.sourceforge.net

The current up-to-date documentation is the Ultimate Psyco Guide.
If it was not included in this distribution ("psycoguide.ps" or
"psycoguide/index.html"), see the doc page:

  *  http://psyco.sourceforge.net/doc.html


DEBUG BUILD
-----------

To build a version of Psyco that includes debugging checks and/or
debugging output, see comments in setup.py.


----------
Armin Rigo.
