{% macro create_dq_results() %}
    {% do run_query("create schema if not exists dq_failures") %}
    {% do run_query(
        "create table if not exists dq_failures.dq_test_results ("
        ~ "test_name varchar, test_kind varchar, model_name varchar, "
        ~ "result varchar, failures bigint, invocation_id varchar, "
        ~ "recorded_at timestamp)"
    ) %}
{% endmacro %}

{% macro save_test_results(results) %}
    {% if execute %}
        {% set tests = results | selectattr('node.resource_type', 'equalto', 'test') | list %}
        {% if tests | length > 0 %}
            {% set names = [] %}
            {% set values = [] %}
            {% for item in tests %}
                {% set node = item.node %}
                {% set kind = 'generic' if node.test_metadata else 'singular' %}
                {% set model = (node.attached_node or '').split('.')[-1] %}
                {% set failures = item.failures if item.failures is not none else 'null' %}
                {% do names.append("'" ~ node.name ~ "'") %}
                {% do values.append(
                    "('" ~ node.name ~ "', '" ~ kind ~ "', '" ~ model ~ "', '"
                    ~ item.status ~ "', " ~ failures ~ ", '" ~ invocation_id
                    ~ "', current_timestamp)"
                ) %}
            {% endfor %}
            {% do run_query(
                "delete from dq_failures.dq_test_results where test_name in ("
                ~ names | join(', ') ~ ")"
            ) %}
            {% do run_query(
                "insert into dq_failures.dq_test_results values " ~ values | join(', ')
            ) %}
        {% endif %}
    {% endif %}
{% endmacro %}
