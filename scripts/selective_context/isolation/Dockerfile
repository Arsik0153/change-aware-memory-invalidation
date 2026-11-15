FROM cami-practical:20261115
USER root
RUN pip install --no-cache-dir --disable-pip-version-check urllib3==1.26.20 chardet==3.0.4 pytest-mock==3.14.0
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTEST_PLUGINS=pytest_mock
USER 65534:65534
