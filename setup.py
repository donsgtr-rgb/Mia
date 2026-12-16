import os
from setuptools import setup

APP = ["desktop_app.py"]
DATA_FILES = [
    ("ui", ["ui/index.html"]),
    ("assets", [f"assets/{p}" for p in os.listdir("assets")] if os.path.isdir("assets") else []),
    ("backend", [
        "backend/server.py",
        "backend/command_router.py",
        "backend/file_tools.py",
        "backend/deck_maker.py",
        "backend/__init__.py",
    ]),
]
OPTIONS = {
    "argv_emulation": False,
    "iconfile": "AppIcon.icns",
    "packages": ["webview"],
    "plist": {
        "CFBundleName": "Mac Assistant",
        "CFBundleDisplayName": "Asisten Lokal macOS",
        "CFBundleIdentifier": "local.don.macassistant",
        "CFBundleVersion": "1.0.0",
        "CFBundleShortVersionString": "1.0.0",
        "NSHighResolutionCapable": True,
    },
}

setup(
    app=APP,
    name="Mac Assistant",
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
