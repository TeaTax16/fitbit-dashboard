# Only Python and the two libraries live in the image. The code and your data are mounted from the folder.
FROM python:3.13-slim
# Git and SSH are for the updater. SSH needs the user it runs as (99, Unraid's nobody) to exist.
RUN apt-get update && apt-get install -y --no-install-recommends git openssh-client && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 99 --gid 100 --home-dir /tmp --no-create-home app
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /app
CMD ["python", "-u", "serve.py", "--no-open"]
