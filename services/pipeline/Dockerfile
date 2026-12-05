# Собирается из корня репозитория: нужны db/ (миграции, газетир) и services/pipeline/
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app/services/pipeline
COPY services/pipeline/requirements.txt .
RUN pip install -r requirements.txt
# Модель эмбеддингов скачивается при сборке, а не при первом запросе
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2')"
COPY db /app/db
COPY services/pipeline /app/services/pipeline
VOLUME /app/services/pipeline/data
ENTRYPOINT ["python", "-m", "nearby_pipeline"]
CMD ["worker"]
