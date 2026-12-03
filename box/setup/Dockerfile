# The MES in a box setup job: stdlib-only Python plus the exact app export and server scripts from this repo.
# Built from the repository root (see docker-compose.yml), so a clone builds the same thing everywhere.
FROM python:3.12-alpine

WORKDIR /mes
COPY appsmith/app/MES_TEST.json /mes/app/MES_TEST.json
COPY box/erpnext/server_scripts/ /mes/erpnext/server_scripts/
COPY box/setup/mesbox.py box/setup/mes_schema.py /mes/setup/

ENV PYTHONUNBUFFERED=1 MESBOX_STATE_DIR=/state
VOLUME /state
ENTRYPOINT ["python", "/mes/setup/mesbox.py"]
CMD ["setup"]
