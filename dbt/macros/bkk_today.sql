{# Bangkok calendar date today; unit tests override it to pin the spine. #}
{% macro bkk_today() %}
    ((now() at time zone 'Asia/Bangkok')::date)
{% endmacro %}
