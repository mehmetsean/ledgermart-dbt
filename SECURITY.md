# Security

Report a problem by opening an issue without private details. If the report has private details, contact Mehmet Tuzunkan through https://www.linkedin.com/in/mstuzunkan and share the details there.

The repo holds synthetic data only and has no credentials. The DuckDB profile holds no secret. The Snowflake and Databricks profiles in `profiles/` read every connection value from an environment variable with no default, and they were never run on a real service ([docs/profiles.md](docs/profiles.md)). No test or workflow connects to a cloud service.

The raw loader refuses a database path that holds `*`, `?`, `[`, `]`, `#` or a backslash, and a database whose side files are symbolic links (see the README). Hard links are not detected.
