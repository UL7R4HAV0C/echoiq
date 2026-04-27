FROM public.ecr.aws/lambda/python:3.11

# numba (librosa's JIT) writes a compile cache at import time; default path (/var/lang/) is
# read-only in Lambda, so force everything into /tmp. Setting this as an ENV guarantees the
# variable is in place before any Python import — belt-and-braces with the os.environ.setdefault
# at the top of lambda_function.py.
ENV NUMBA_CACHE_DIR=/tmp/numba_cache
ENV MPLCONFIGDIR=/tmp/mpl_cache

# soundfile >=0.12 wheel bundles libsndfile with mp3/flac/ogg support — no system package needed.
# For .mp4/.m4a, imageio-ffmpeg ships a static ffmpeg binary usable by librosa's audioread path.
COPY requirements.txt ${LAMBDA_TASK_ROOT}/
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --only-binary=:all: -r ${LAMBDA_TASK_ROOT}/requirements.txt

# Expose the imageio-ffmpeg static binary on PATH so librosa/audioread can decode .mp4/.m4a
RUN ln -sf "$(python -c 'import imageio_ffmpeg, sys; sys.stdout.write(imageio_ffmpeg.get_ffmpeg_exe())')" /usr/local/bin/ffmpeg

COPY lambda_function.py ${LAMBDA_TASK_ROOT}/

CMD ["lambda_function.lambda_handler"]
