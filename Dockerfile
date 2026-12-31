ARG BUILD_FROM=alpine:3.21
FROM ${BUILD_FROM}

ENV LANG=C.UTF-8
RUN apk add --no-cache python3 py3-paho-mqtt py3-pyserial jq

COPY run.sh monitor.py /
RUN chmod a+x /run.sh /monitor.py

CMD ["/run.sh"]
