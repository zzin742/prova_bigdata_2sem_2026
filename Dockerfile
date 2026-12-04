# Ambiente da Prova Final de Big Data (MercadoFacil)
# Python 3.10 + JDK 17 + bibliotecas pinadas em requirements.txt.
#
# Build:  docker build -t mercadofacil .
# Uso:    docker run --rm --network none -v "$PWD/saida:/saida" mercadofacil \
#             ./run.sh wordcount --input data/amostra/titles.txt --output /saida/wordcount.csv

# bookworm (Debian 12) ainda distribui o OpenJDK 17; a tag "3.10-slim" sem
# sufixo já aponta para trixie (Debian 13), que não tem o pacote 17.
FROM python:3.10-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# JDK headless 17 (inclui javac, jps, jstack etc., além do runtime) e procps
# (os scripts do Spark usam `ps`). Sem recomendados para manter a imagem pequena.
RUN apt-get update \
    && apt-get install -y --no-install-recommends openjdk-17-jdk-headless procps \
    && rm -rf /var/lib/apt/lists/* \
    # JAVA_HOME independente da arquitetura (amd64 ou arm64, ex.: Mac M1).
    && ln -s "$(dirname "$(dirname "$(readlink -f "$(command -v java)")")")" /opt/java
ENV JAVA_HOME=/opt/java \
    SPARK_LOCAL_IP=127.0.0.1 \
    PYSPARK_PYTHON=python3 \
    PYSPARK_DRIVER_PYTHON=python3

WORKDIR /app

# Dependências antes do código: a camada fica em cache entre builds.
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && python -c "import pyspark, pandas, pyarrow, numpy, sklearn, pytest, hypothesis; print('pyspark', pyspark.__version__)"

COPY . .
RUN chmod +x run.sh

ENV PYTHONPATH=/app/src

EXPOSE 8000
CMD ["./run.sh", "--help"]
