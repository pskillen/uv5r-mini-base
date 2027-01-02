# Releasing UV-5R Mini base

Publish source only. Include the [MIT licence](../LICENSE), the host tools,
the owner's patch sources, tests and documentation. Check the file list.
Exclude build outputs, private scripts, dumps, key files and generated images.

Keep the SDK bundle, extracted loader and every cable update out of releases.
An update contains original stock bytes and a packed loader. The third-party
SDK copy has no stated licence. The [cable tool](install.md) checks the user's
own inputs. A game image may also contain data with separate rights.
