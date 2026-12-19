# docker build -t ontoslice .
# docker run --rm -v "$PWD:/data" -v ontoslice-cache:/cache ontoslice run note.txt -c clinical --mode dictionary
FROM python:3.12-slim
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[shacl]"
ENV ONTOSLICE_CACHE=/cache
WORKDIR /data
ENTRYPOINT ["ontoslice"]
