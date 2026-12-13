# LHDC for Bluetooth headphones, built on the person's computer

Sunna OS ships **no LHDC code**, neither source nor built. LHDC is Savitech's codec. Google publishes an encoder for
it in the Android source under Apache 2.0, but the terms around LHDC itself are vague. So it's opt-in, and each
computer that wants it downloads the encoder from Google and builds it there:

- in the installer: *Extras › LHDC, built on this computer* (off unless ticked), done by `huginn-first-start` after
  the first start;
- later: *Settings › Bluetooth › LHDC*, through `huginn-system-settings lhdc add|remove` and pkexec.

Both run `huginn-lhdc` (`apps/huginn_lhdc.py`). Everyone else has Ubuntu's own Bluetooth audio
(`libspa-0.2-bluetooth`): SBC, LDAC, aptX, aptX HD, LC3, Opus and FastStream.

## What's here

- `pipewire-bluez5/`: PipeWire 1.6.2's Bluetooth plugin (MIT), with PipeWire's four LHDC V5 commits from
  after 1.6.8, cherry-picked, and Ubuntu's Bluetooth fixes (`COMMITS.txt`). It's the same plugin Ubuntu ships, plus
  the glue that hands audio to the encoder. A small `meson.build` builds just this plugin. The glue has no encoder in
  it, and without `liblhdcv5` the LHDC part isn't built (`-Dlhdc=auto`).
- `encoder/`: Sunna's own build shims for the encoder: `log/log.h` (Android's log macros), `lhdcv5.map` (what the
  library exports) and `Cargo.lock` (the Rust crates it builds with, from crates.io, pinned).

## What a computer downloads

1. **The encoder, from Google:** `platform/packages/modules/Bluetooth` at `c77db469de80f86660bc053bec4dee0c5d4b947c`
   (tag `android-17.0.0_r1`), the folder `system/audio/codecs/lhdcv5`, as Gitiles' tarball. It is only used if its
   git tree hash is `ae18507b0f80d4bc4eea55edb7e1b2a27ebd211a`, the folder Google published at that commit.
   - If Google can't be reached, the copy in `github.com/DBeidachazi/liblhdcv5` at
     `0df76b08196dc26e460404189279b17a7101af74` (`aosp/`) is used instead. Only parts with known hashes are taken:
     `src/` must hash to the same tree as Google's (`bcd9a20f…`), `include/lhdcv5BT.h` to the same file (`d0bb7675…`).
     That copy's `lhdcv5_api.h` and `Cargo.toml` differ from Google's in one line each, and are checked against
     their own hashes.
2. **The Rust crates the encoder uses**, from crates.io, checked by cargo against `Cargo.lock`.
3. **Ubuntu's packages to build with** (Rust, a C compiler, Meson, the codecs' headers). Whatever wasn't installed
   before is removed again afterwards, except libraries the built plugin needs at run time.

The build makes two changes on the computer, and neither touches the encoder:

- the C header's `lhdcv5_enc_ffi_init()` becomes `lhdcv5_enc_ffi_init(void)`;
- the Rust crate is built as a static library at `opt-level` 3, through cargo's options, not by editing its
  `Cargo.toml`.

The encoder goes to `/usr/local/lib/<multiarch>/liblhdcv5.so`. The plugin replaces Ubuntu's in
`/usr/lib/<multiarch>/spa-0.2/bluez5/`. Ubuntu's files are set aside with `dpkg-divert --local` as `*.ubuntu`, so
Ubuntu's updates don't overwrite it. *Remove* puts them back.
