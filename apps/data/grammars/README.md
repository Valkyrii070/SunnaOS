# VS Code's grammars

The syntax grammars (TextMate) and language settings of the extensions that come with Visual Studio Code, as
Forge colours code with them (apps/huginn_textmate.py). From https://github.com/microsoft/vscode, `extensions/`,
at commit 3a1b4ed48dd0c8518f4cbee18e546b51979a71f4.

Each folder keeps the extension's grammar files and language configuration as they were (the JSON written
without spaces), and a package.json cut down to the languages and grammars it adds. VS Code is under the MIT
licence (LICENSE.txt); many grammars come from other projects, under their own licences: each folder's
cgmanifest.json names where its grammar came from, and ThirdPartyNotices.txt has their licence texts.

To update: take the same files from a newer commit and run scripts/tests/code_grammars_test.py.
