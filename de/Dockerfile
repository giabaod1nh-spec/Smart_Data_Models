FROM python:3.12-slim

WORKDIR /app

COPY de/requirements.txt de/requirements.txt
RUN pip install --no-cache-dir -r de/requirements.txt

COPY contracts/ contracts/
COPY de/ de/

# Existing TCCS materializer reads static topology/profile inputs; no SUMO process.
COPY Visualize/configuration/ Visualize/configuration/
COPY Visualize/topology/ Visualize/topology/
COPY Visualize/generated/ Visualize/generated/
COPY Visualize/simulation/analytics_timing.py Visualize/simulation/analytics_timing.py
COPY Visualize/Visualize/intersection.net.xml Visualize/Visualize/intersection.net.xml

ENV PYTHONPATH=/app
ENV DE_HOST=0.0.0.0
ENV DE_PORT=8080

EXPOSE 8080 8091 8092 8095 8096 8097 8098
