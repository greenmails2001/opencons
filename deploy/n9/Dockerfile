ARG UPSTREAM_IMAGE=ghcr.io/datadrivenconstruction/openconstructionerp@sha256:08abf4940f1a9e3c9ee6d344fb5486ef72d4d3495944d3fe7fa7dfc196c7e14e
FROM ${UPSTREAM_IMAGE}
COPY --chown=oe:oe backend/app/config.py /app/backend/app/config.py
COPY --chown=oe:oe backend/app/modules/users/router.py backend/app/modules/users/service.py /app/backend/app/modules/users/
COPY --chown=oe:oe backend/locales/vi.json /app/backend/locales/vi.json
COPY --chown=oe:oe frontend/dist/ /app/backend/app/_frontend_dist/
