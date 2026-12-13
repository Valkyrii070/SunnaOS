#!/bin/sh
# Offline translation (Argos Translate) for the Translate app. Ubuntu doesn't package it, so it comes from PyPI.
# It is asked for with the CPU-only build of its largest part (PyTorch); the ordinary build drags in graphics-card
# libraries and came to 5.5 GB when measured. If it can't be fetched (or isn't exactly what's pinned below) this step
# is skipped and the image is built without it: Translate then says the translator isn't installed, and nothing else
# is affected. Language packs are not in the image: each person fetches the ones they want inside the app (about 100 MB
# a direction). To leave Translate out on purpose, delete this file.
#
# Pinned: every package at an exact version with its SHA-256 (pip --require-hashes), so a package replaced on PyPI or
# a new release of a dependency can't change what goes into the image (it ran into the system Python of every app).
# The lock was made 2026-12-05 for Python 3.14 on x86_64 (argostranslate 1.11.0 and what it needs). To bump it:
# resolve again with pip's --report (the stand-in for CPU torch and the command are in docs/notes.md) and commit.
# PyTorch's CPU index wasn't reachable from where the lock was made: its hash was read from the index page and
# should be confirmed on a build machine once (pip download torch==2.9.1+cpu --no-deps --index-url
# https://download.pytorch.org/whl/cpu, then sha256sum); a wrong one only leaves Translate out.
apt-get install -y python3-pip python3-venv || exit 0
python3 -m venv --system-site-packages /opt/huginn-translate || exit 0
cat > /tmp/huginn-translate-torch.txt <<'LOCK'
torch==2.9.1+cpu --hash=sha256:88adf5157db5da1d54b1c9fe4a6c1d20ceef00e75d854e206a87dbf69e3037dc
LOCK
cat > /tmp/huginn-translate-lock.txt <<'LOCK'
annotated-doc==0.0.7 --hash=sha256:6bc31bbbec6dfaaedc1676dbc11dbda96fe22a2b5c400e9ebad113fec44a9dc6
annotated-types==0.8.0 --hash=sha256:f072f4d804ea359e4eaf198b1af7a8b0943881a87f31bb764f8bf219bb9419e0
anyio==4.16.0 --hash=sha256:c66ae634e0b8228396b801741beb3294326d4b6102f7bba4041c0dfb58c29026
argostranslate==1.11.0 --hash=sha256:a89b42d82f40843900338f9ac60d4c82fda590b6898247f5d0c15d46731ca7df
blis==1.3.4 --hash=sha256:b65a69b7a9d40e150ab5bedcf910e16398efdba354a67cb8c55bbd5f34b33cc2
catalogue==2.0.10 --hash=sha256:58c2de0020aa90f4a2da7dfad161bf7b3b054c86a5f09fcedc0b2b740c109a9f
certifi==2026.11.20 --hash=sha256:7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f
charset-normalizer==3.5.3 --hash=sha256:ee9de080e8d6221bbe4ba2667367b1cee0f47a53f60ffc5e431b698cd2f2b214
click==8.5.1 --hash=sha256:8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37
cloudpathlib==0.26.0 --hash=sha256:abcd7f54bcbb2fbb79c0e96b79241f08866760aee6276586882b3558672d571b
cloudpickle==3.1.3 --hash=sha256:1654f4f18e416447210a63c5c25a135d65a292156aa5fa519dfa4baf7726dddb
confection==1.3.4 --hash=sha256:6c2e1ae87de7d989a79bdb62977eb9c43c28fb3371f3462492667eb0520e6796
ctranslate2==4.9.2 --hash=sha256:81d33ffa285c16ae5e3525d800b2c8227163b1e5ffe685416afa11b653e4aba5
cymem==2.0.16 --hash=sha256:2af2dae5328dbbaf15613ff0d0c165a0f8263a35c826fc5fabf7e2ee587dd7f9
emoji==2.16.0 --hash=sha256:c4230d80640def9071599ff56b1b5950fe13a2a94c0da98c5deab12431b24330
filelock==4.3.3 --hash=sha256:a03c1dac54ffe24bd0e8478b37aa19d8f89186a9ccc90e2acac88ad809deb3b3
flatbuffers==25.12.19 --hash=sha256:7634f50c427838bb021c2d66a3d1168e9d199b0607e6329399f04846d42e20b4
fsspec==2026.9.0 --hash=sha256:8dd6e646e99ea382bd85f97a45e6b526a442d79423a7dc673f1e2756d05fcb5f
h11==0.16.0 --hash=sha256:63cf8bbe7522de3bf65932fda1d9c2772064ffb3dae62d55932da54b31cb6c86
httpcore==1.0.9 --hash=sha256:2d400746a40668fc9dec9810239072b40b4484b640a8c38fd654a024c7a1bf55
httpx==0.29.0 --hash=sha256:6734dcf742ced6e8018e45d3f9f7728975b6b3e1085a24f3e2c056069d858bd1
idna==3.21 --hash=sha256:387ab0bbea1ee7a196ea5b24eb007bad0242cc3127fe96713939942bc9e720d7
Jinja2==3.1.6 --hash=sha256:85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67
joblib==1.6.0 --hash=sha256:3dbbf9f6e4b592a2357b854608e980fe6390d131d7a82f011a377ef2ebef7aba
markdown-it-py==4.3.0 --hash=sha256:7aa1511a46c39138de78d9eba92ce47e63124d8003fc98b3a351909e04239efa
MarkupSafe==3.0.4 --hash=sha256:a8e9f292fcda89b324f2f5c91d13f1424a153e40fc2756f38ee23b15835ff300
mdurl==0.1.2 --hash=sha256:84008a41e51615a49fc9966191ff91509e3c40b939176e643fd50a5c2196b8f8
minisbd==0.9.5 --hash=sha256:a573a3bb62349a5a7f22f6e12c8305814dbe6765d83bcb034c6f780d1e69d1df
mpmath==1.3.0 --hash=sha256:a0b2b9fe80bbcd81a6647ff13108738cfb482d481d826cc0e02f5b35e5c88d2c
murmurhash==1.0.16 --hash=sha256:294f6c11018d7820ae9580837b744a428dc01ef9f6f5241f8c468c6e8a421afb
networkx==3.7 --hash=sha256:e3fd2c13a7814cee3746340d8d7f8598a67f16a58bf47fb7f8793fab6efca1b0
numpy==2.5.5 --hash=sha256:c48960d420e90cf305cb1fde0d4e6082cc90512cda87a9acf0b6e04e91cf4abe
onnxruntime==1.32.0 --hash=sha256:48b878f9551d465aa79ee94ecaf49a1f6b5d27f2975efa775ded374db14d0af1
packaging==26.4 --hash=sha256:81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2
preshed==3.0.16 --hash=sha256:05481b5cf40c9fbf82fb59bc613c499be4897e6da520fdc0747feb9f54b7f3eb
protobuf==7.36.2 --hash=sha256:89f23aa53c24553a2416fd4fd1ec06f74fa42b14b546d8883128813f775bbfd2
pydantic==2.14.4 --hash=sha256:653a2ad9f6d8858529c77c72717d0ea991d6c6837fe683246b2f4b2bbfc3fadc
pydantic_core==2.50.5 --hash=sha256:88b543705849d0c59343f97c38296dbf59eb7b3c9565bd4fe1ed638ba38da5ed
Pygments==2.21.0 --hash=sha256:2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9
PyYAML==6.0.4 --hash=sha256:c604dc2613c417130479cdd6e55c2faa691b6365aa82b3dafddfcecc2eaf1ac7
regex==2026.12.2 --hash=sha256:2598eb7d574f826ce5e502d251593604fc8d762364550a287fc6057d16c807b0
requests==2.34.2 --hash=sha256:2a0d60c172f83ac6ab31e4554906c0f3b3588d37b5cb939b1c061f4907e278e0
rich==15.0.0 --hash=sha256:33bd4ef74232fb73fe9279a257718407f169c09b78a87ad3d296f548e27de0bb
sacremoses==0.1.1 --hash=sha256:31e04c98b169bfd902144824d191825cd69220cdb4ae4bcf1ec58a7db5587b1a
sentencepiece==0.2.3 --hash=sha256:22dce81a65b8a1819eef9fef4970d6581ea0cbde7f58fbbbb42521535eba15e2
setuptools==84.2.1 --hash=sha256:ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2
shellingham==1.5.4 --hash=sha256:7ecfff8f2fd72616f7481040475a65b2bf8af90a56c89140852d1120324e8686
smart_open==10.0.3 --hash=sha256:675c34412305b63eb8baa4d85e92f4bf939b7393b68fe1bdcabf8977cecc07ab
spacy-legacy==3.0.12 --hash=sha256:476e3bd0d05f8c339ed60f40986c07387c0a71479245d6d0f4298dbd52cda55f
spacy-loggers==1.0.5 --hash=sha256:196284c9c446cc0cdb944005384270d775fdeaf4f494d8e269466cfa497ef645
spacy==3.8.18 --hash=sha256:2a3fdda935fea0a9b36ceb82189540d69347d3c9e1121bddaf217a24899b8a00
srsly==2.5.6 --hash=sha256:7688387c2492c64983b72d8a108a8d6be66578ab304bbd07b1ea37a185398f0d
stanza==1.10.1 --hash=sha256:d0ebc22c7e7a201077e0ed88d2450e654acadb4ea0d8584d5a5eb2ae1e65c060
sympy==1.14.0 --hash=sha256:e091cc3e99d2141a0ba2847328f5479b05d94a6635cb96148ccb3f34671bd8f5
thinc==8.3.14 --hash=sha256:a90ed9256ccf8932c1b8e7c9d5a6eab64187e15043c2138dd9147000b5d77e23
tqdm==4.70.1 --hash=sha256:c293e525e6fef9c20e8728fd4612df02a0aa31bb5fe91ecd93e123b1b7bffa73
typer==0.29.3 --hash=sha256:1fd37275046faecc86caa2e0e313978c10db71533fc0fe1a48f4e03a60efc23c
typing-inspection==0.4.5 --hash=sha256:bc210535442b39e1bf2805e0c7a17dfd6a4ace760c84c7f7d16245d23a6b1c39
typing_extensions==4.16.0 --hash=sha256:481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
urllib3==2.8.0 --hash=sha256:0cf3cae568d36aa9576b28dfb35f11328f1cb974ca7647d9475ebb86c75ac6e3
wasabi==1.1.3 --hash=sha256:f76e16e8f7e79f8c4c8be49b4024ac725713ab10cd7f19350ad18a8e3f71728c
weasel==1.0.1 --hash=sha256:a7d37540e4b5e53c783bae292d2e5dfaa8f6054160cec633e0782afce89c504d
wrapt==2.5.2 --hash=sha256:59b7e6d1dea7c3f38bab21954f587499c27c16ea537058eee4add6e4da1780ea
LOCK
pip=/opt/huginn-translate/bin/pip
if $pip install --no-cache-dir --require-hashes --only-binary=:all: --no-deps --index-url https://download.pytorch.org/whl/cpu \
        -r /tmp/huginn-translate-torch.txt \
   && $pip install --no-cache-dir --require-hashes --only-binary=:all: --no-deps -r /tmp/huginn-translate-lock.txt; then
    # The apps run on the system Python: let it see the translator's packages.
    site=$(python3 -c 'import site; print(site.getsitepackages()[0])')
    echo "$(echo /opt/huginn-translate/lib/python3*/site-packages)" > "$site/huginn-translate.pth"
    echo "Translate: installed ($(du -sh /opt/huginn-translate | cut -f1))."
else
    rm -rf /opt/huginn-translate
    echo "Translate: could not be fetched as pinned, so the image is built without it."
fi
rm -f /tmp/huginn-translate-torch.txt /tmp/huginn-translate-lock.txt
exit 0
