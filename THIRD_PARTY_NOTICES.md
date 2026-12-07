# Third-party notices

ACR Reader Agent 1.7.2 is distributed under GPL-3.0-only. The project uses the
following third-party components. This list is provided for attribution and does
not replace the license texts supplied by the copyright holders.

| Component | Version | License | Copyright / notes |
|-----------|---------|---------|-------------------|
| PyQt6 | 6.x | GPL-3.0-only | Riverbank Computing Limited. PyQt6 is available under GPLv3 or a commercial license. |
| Qt 6 | 6.x | LGPL-3.0 / GPL-3.0 | The Qt Company and contributors. |
| pyscard | 2.x | LGPL-2.1-or-later | Smart card library. |
| pynput | 1.7+ | LGPL-3.0-or-later | Keyboard control library. |
| PyInstaller | 6.x | GPL-2.0-or-later with bootloader exception | Used to build the Windows executable. |
| Pillow | 10+ | MIT-CMU | Used only to build the application icon. |
| app_icon.ico, app_icon.png | — | Original work | Created for this project. |

The Windows executable is built with PyInstaller and bundles PyQt6, Qt,
pyscard and pynput. Redistribution of the executable must comply with GPLv3 and
with the licenses of the bundled components.

Full texts of the GNU licenses are in the LICENSES directory:
GPL-3.0-only.txt, LGPL-3.0.txt, LGPL-2.1.txt and GPL-2.0.txt.
