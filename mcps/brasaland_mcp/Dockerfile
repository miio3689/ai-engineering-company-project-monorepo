FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir uv \
    && uv pip install --system --no-cache -r requirements.txt

COPY . /app/mcps/brasaland_mcp
# Incident enums and labels shared with the API.
COPY --from=packages /shared/python /app/packages/shared/python

EXPOSE 8765

CMD ["python", "-m", "mcps.brasaland_mcp.server"]
