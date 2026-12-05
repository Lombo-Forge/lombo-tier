# Notice

Copyright (C) 2026 Lombo-Forge contributors. Licensed under the GNU General Public License v3.0
(see [LICENSE](LICENSE)).

Not affiliated with or endorsed by the Jellyfin project. "Jellyfin" is used only to say what this
works with.

## Credits

- Cinzel (type for the banner and icon artwork): SIL Open Font License 1.1.
- Works on a [mergerfs](https://github.com/trapexit/mergerfs) pool (ISC): it moves folders between the pool's branch
  folders directly and never runs mergerfs. No mergerfs code is included.
- Lowers its own disk priority with `ionice` (util-linux, GPL-2.0-or-later), run as a separate program when it is
  installed.
- Talks to Jellyfin (GPL-2.0) over its HTTP API, as documented by that project. No Jellyfin code is included.
