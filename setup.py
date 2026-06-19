from setuptools import setup, find_packages

setup(
    name="MSContent-Downloader",
    version="1.0.0",
    packages=find_packages(),
    install_requires=[
        "beautifulsoup4==4.15.0",
        "cairosvg==2.9.0",
        "click==8.4.1",
        "Flask==3.1.3",
        "markdownify==1.2.2",
        "playwright==1.60.0",
        "PyYAML==6.0.3",
        "lxml==6.0.1",
        "Requests==2.34.2",
        "rich==15.0.0",
        "setuptools==82.0.1",
    ],
)