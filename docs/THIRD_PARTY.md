# Third-party material

| Material | Source and terms | Scope |
| --- | --- | --- |
| RIDER PHANTOM MRI | Jackson (2015), TCIA, [DOI](https://doi.org/10.7937/k9/tcia.2015.mi4qddhu), [CC BY 3.0 Unported](https://creativecommons.org/licenses/by/3.0/) | Exact public complete-series ZIP, source metadata, received test objects and derived previews. Retain [the full notice](../sources/NOTICE.md) and TCIA usage-policy link. |
| DCMTK 3.7.1 | [Official repository](https://github.com/DCMTK/dcmtk), [exact COPYRIGHT](../sources/notices/DCMTK-COPYRIGHT.txt) | Source-built owned native tools; only recorded loopback listener substitutions. The project MIT licence does not replace upstream notices. |
| pydicom 3.0.1 | [pydicom](https://github.com/pydicom/pydicom), MIT | Maintained DICOM application parser; independent verifier does not import it. |
| NumPy 2.3.5 | [NumPy](https://github.com/numpy/numpy), BSD-3-Clause | Bounded image pixel/window operations. |
| Pillow 12.0.0 | [Pillow](https://github.com/python-pillow/Pillow), MIT-CMU licence | Derived PNG encoding and resize. |
| Public Sans | [Google Fonts pinned source](https://github.com/google/fonts/tree/5026800714d07231937d92eb4cceabf06e05d74e/ofl/publicsans), [OFL](../web/fonts/PublicSans-OFL.txt) | Locally bundled variable font. |
| DM Mono | [Google Fonts pinned source](https://github.com/google/fonts/tree/5026800714d07231937d92eb4cceabf06e05d74e/ofl/dmmono), [OFL](../web/fonts/DMMono-OFL.txt) | Locally bundled regular font. |

Exact font file hashes and original URLs are in [the font manifest](../web/fonts/manifest.json). Dataset archives and tool/font notices preserve their original bytes. Application code is under [MIT](../LICENSE); employer text is referenced by URL and summarized only for responsibility mapping.

Protocol references: [DICOM PS3.7 message exchange](https://dicom.nema.org/medical/dicom/current/output/html/part07.html), [PS3.8 network communication](https://dicom.nema.org/medical/dicom/current/output/html/part08.html), [PS3.5 data structures/encoding](https://dicom.nema.org/medical/dicom/current/output/html/part05.html), and [PS3.3 C.11.2 windowing](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.11.2.html). The application implements a restricted test workflow, not a certified or complete standards implementation.
