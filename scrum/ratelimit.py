import time

from django.core.cache import cache


def esta_limitada(request, clau, limit, window):
    identificador = (
        str(request.user.pk)
        if request.user.is_authenticated
        else request.META.get("REMOTE_ADDR", "")
    )
    finestra = int(time.time() // window)
    cache_key = "rate-limit:{}:{}:{}".format(clau, identificador, finestra)

    if cache.add(cache_key, 1, window * 2):
        return False
    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.set(cache_key, 1, window * 2)
        return False
    return count > limit
