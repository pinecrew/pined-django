"""
django-rq.

Field names follow what `django_rq` reads: `RQ_QUEUES`, the `RQ` dict, and
a few `RQ_*` settings it fetches with `getattr(settings, name, default)`.
"""

from typing import Annotated, Any, Literal

try:
    from pydantic import BaseModel, Field, PlainSerializer, RedisDsn
except ImportError as exc:
    msg = 'To use `settings`, install package with "settings" option: pined-django[settings].'
    raise ImportError(msg) from exc

from pined.django.settings.utils import UNSET, DjangoModel, DropUnset, Unset


class RQQueue(DjangoModel):
    """
    One entry of `RQ_QUEUES`.

    The connection is one of: `url`; `host` and `port`; `unix_socket_path`;
    `use_redis_cache`, naming a cache alias; or `sentinels` with
    `master_name`. `django_rq` checks them in that order.

    Note:
        With `url`, `django_rq` builds the client with `Redis.from_url()`,
        which never sees `redis_client_kwargs`. redis-py 8 speaks RESP3 by
        default and then tries `CLIENT MAINT_NOTIFICATIONS`, which a server
        or proxy without it refuses. Turning that off takes the URL itself:
        `redis://host:6379/0?protocol=2`.
    """

    url: Unset[Annotated[RedisDsn, PlainSerializer(str)]] = UNSET

    host: Unset[str] = UNSET
    port: Unset[int] = UNSET
    db: Unset[int | None] = UNSET
    username: Unset[str | None] = UNSET
    password: Unset[str | None] = UNSET
    ssl: Unset[bool] = UNSET
    ssl_cert_reqs: Unset[str | None] = UNSET
    redis_client_kwargs: Unset[dict[str, Any]] = UNSET

    unix_socket_path: Unset[str] = UNSET
    use_redis_cache: Unset[str] = UNSET

    sentinels: Unset[list[tuple[str, int]]] = UNSET
    master_name: Unset[str] = UNSET
    sentinel_kwargs: Unset[dict[str, Any]] = UNSET
    connection_kwargs: Unset[dict[str, Any]] = UNSET
    socket_timeout: Unset[float | None] = UNSET

    default_timeout: Unset[int] = UNSET
    default_result_ttl: Unset[int] = UNSET
    # `async` is a keyword, so the field cannot be named after the key.
    is_async: Unset[bool] = Field(default=UNSET, serialization_alias="ASYNC")
    serializer: Unset[str] = UNSET
    queue_class: Unset[str] = UNSET


class RQ(DjangoModel):
    """
    The `RQ` dict: classes and defaults shared by every queue.

    `AUTOCOMMIT` is left out: `django_rq` deprecates it for `COMMIT_MODE`.
    """

    commit_mode: Unset[Literal["auto", "on_db_commit", "request_finished"]] = UNSET
    default_result_ttl: Unset[int] = UNSET

    worker_class: Unset[str] = UNSET
    job_class: Unset[str] = UNSET
    queue_class: Unset[str] = UNSET
    scheduler_class: Unset[str] = UNSET


class RQSettings(DropUnset, BaseModel):
    """
    `RQ_QUEUES`, `RQ`, and the `RQ_*` settings beside them.
    """

    rq_queues: Unset[dict[str, RQQueue]] = UNSET
    rq: Unset[RQ] = UNSET

    rq_exception_handlers: Unset[list[str]] = UNSET
    rq_show_admin_link: Unset[bool] = UNSET
    rq_name: Unset[str] = UNSET
    rq_burst: Unset[bool] = UNSET
    rq_api_token: Unset[str] = UNSET
