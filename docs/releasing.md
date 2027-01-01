# Releasing UV-5R Mini base

Publish source only. Include the [MIT licence](../LICENSE), source, tests and
documentation. Check the file list and exclude build outputs, private support
files, dumps, keys and generated images.

A cable update contains stock bytes and a packed loader. Creating it also
requires the individual radio's key. A game image may contain game data with
separate distribution rights. Keep all these files out of release archives.
