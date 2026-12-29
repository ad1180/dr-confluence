FROM python:3.12-slim

RUN useradd --create-home --home-dir /home/app appuser
WORKDIR /home/app
COPY requirements.txt export_space.py ./
RUN pip install --no-cache-dir -r requirements.txt \
    && chown -R appuser:appuser /home/app
USER appuser

ENV PYTHONUNBUFFERED=1
CMD ["python", "export_space.py", "--publish"]
