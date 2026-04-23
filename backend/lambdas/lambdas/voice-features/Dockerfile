FROM public.ecr.aws/lambda/python:3.11

# Native libs for soundfile + ffmpeg for mp3/m4a decode
RUN dnf install -y libsndfile ffmpeg && dnf clean all

COPY requirements.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt

COPY lambda_function.py ${LAMBDA_TASK_ROOT}/

CMD ["lambda_function.lambda_handler"]
