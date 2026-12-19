FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8787 VOX_DB=/data/desk.db
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock && useradd -m -u 10001 voxapp && mkdir /data && chown voxapp /data
COPY vox ./vox
COPY run.py ./
USER voxapp
EXPOSE 8787
CMD ["python","run.py"]
