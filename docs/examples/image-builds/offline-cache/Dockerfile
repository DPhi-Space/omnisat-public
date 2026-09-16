ARG BASE_IMAGE=registry.dphi.space/base/pytorch:25.08-py3
FROM ${BASE_IMAGE}

ARG DEVPI_SIMPLE_URL
ARG PYTHON_PACKAGE

USER root

# --isolated ignores package-index settings from the base image. Supply only an
# operator-approved HTTPS package mirror; never put credentials in this argument.
RUN python -m venv /opt/offline-venv \
    && /opt/offline-venv/bin/pip install --isolated --no-cache-dir \
    --index-url "${DEVPI_SIMPLE_URL}" \
    "${PYTHON_PACKAGE}"

RUN /opt/offline-venv/bin/python -c 'import six; print(f"six {six.__version__} from approved mirror")'

USER 1000
CMD ["/opt/offline-venv/bin/python", "-c", "import six; print(six.__version__)"]
