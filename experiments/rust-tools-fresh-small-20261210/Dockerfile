FROM cami-rust-tools-real-requests:20261209
USER root
RUN python -c "import pathlib,site; pathlib.Path(site.getsitepackages()[0],'cami_cachetools_source.pth').write_text('/workspace/src\n')"
USER 65534:65534
WORKDIR /workspace
