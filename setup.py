from setuptools import setup

setup(
    name="social-content",
    version="1.0.0",
    py_modules=["scripts.schedule"],
    install_requires=[
        "requests>=2.31.0",
        "pyyaml>=6.0",
        "python-dateutil>=2.8.2",
    ],
    entry_points={
        "console_scripts": [
            "social=scripts.schedule:main",
        ],
    },
)
