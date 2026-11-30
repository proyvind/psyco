======================================================================
               Psyco, the Python Specializing Compiler
======================================================================


                             VERSION 1.6
                             -----------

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
