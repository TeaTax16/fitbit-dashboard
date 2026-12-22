# Only Python and the two libraries live in the image. The code and your data are mounted from the folder.
FROM python:3.13-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /app
CMD ["python", "-u", "serve.py", "--no-open"]
