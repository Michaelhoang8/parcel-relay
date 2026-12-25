# Did all 12 pictures make it?

A scanner takes 12 pictures and sends them across the hospital. This project breaks something on the way and shows what the doctor ends up looking at.

![Choosing a problem and three rules, then watching MRI pictures land on a light box](docs/images/light-box.webp)

**Try it:** download [`films/index.html`](films/index.html) and open it. It’s one file and works offline.

Pick a problem, like a lost reply or a picture that gets mirrored. Then set three rules: try again or give up, what to do with a repeated ID, and whether anyone checks at the end. The aim isn’t to stop every problem. It’s to make sure none of them can hide.

All 96 mixes were really sent, in DICOM, the language scanners and hospital computers use. The page plays back what happened.

## The real thing

The other half is an app that does the sending on your own computer. It uses DCMTK, a set of DICOM tools written in C++, and keeps track of every file.

![The transfer app, with the scan on a light box and a list of what arrived](docs/images/app.webp)

- **A lost reply doesn’t make a double.** The scanner sends the picture again, and the app counts it once.
- **A changed picture gets caught.** If the ID is the same but the picture isn’t, it’s set aside and the sending stops until a person looks.
- **A crash doesn’t lose anything.** If the app dies right after a file lands, it finds that file when it starts again.
- **Notes can’t be overwritten by accident.** If two people edit the same one, the second is told.

## Run it

You need Python 3.13, a C++ compiler, CMake and Ninja. The first step builds DCMTK from source, which takes a few minutes. Everything stays inside `.runtime/`.

```sh
python -m venv .runtime/venv
.runtime/venv/bin/python -m pip install -r requirements.txt
.runtime/venv/bin/python scripts/bootstrap.py --cmake cmake --ninja ninja
.runtime/venv/bin/python scripts/seed_demo.py --workspace .runtime/demo
.runtime/venv/bin/python -m relay.server --workspace .runtime/demo --port 8921
```

Then open http://127.0.0.1:8921. On Windows, use `.runtime/venv/Scripts/python.exe` and a Visual Studio command prompt ([more about building it](docs/TOOLCHAIN.md)).

<details>
<summary><b>Good to know</b></summary>

- The pictures are from a real MRI scanner. There’s no patient: it’s a bundle of gel tubes used to test the machine.
- The problems are made on purpose, on one computer. This has never been connected to a hospital.
- The check at the end is part of DICOM, called storage commitment. It only compares ID numbers, which is why a mirrored picture gets past it.
- The recordings in `films/recorded.json` use pynetdicom, a Python version of DICOM. The app uses DCMTK. Neither is a mock.
- More: [how it’s built](docs/ARCHITECTURE.md), [what to do when something goes wrong](docs/RUNBOOK.md), [how it was tested](docs/VALIDATION.md), [other people’s code in here](docs/THIRD_PARTY.md). The very first version is in [`legacy/`](legacy).

</details>

## Checking it

```sh
python -m unittest discover -s tests
node --test films/story.test.js
python -m films.record --check
python scripts/qualify.py --workspace .runtime/fresh --output .runtime/results
```

The third one sends all 96 mixes again and compares them with the saved recordings. The last one breaks the real app on purpose, over and over. Then a separate program that shares no code with it reads the files and checks the result.

## Credit

Pictures: Jackson, Edward F. (2015). *RIDER PHANTOM MRI* [Data set]. The Cancer Imaging Archive. [doi:10.7937/k9/tcia.2015.mi4qddhu](https://doi.org/10.7937/k9/tcia.2015.mi4qddhu), [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). Cropped and shrunk for the light box page. [Full terms](sources/NOTICE.md).

Code: [MIT](LICENSE). Fonts: Grandstander and Figtree, under the SIL Open Font License.
