# Architecture Overview

## Design Philosophy
seismic-linter follows a modular architecture with three main components:

1. **Static Analyzer**: AST-based code inspection
2. **Runtime Hooks**: `verify_monotonicity` and `validate_split_integrity`, for scripts and tests
3. **Command line and integrations**: CLI, pre-commit hook and GitHub Action

## Component Diagram

```mermaid
graph TD
    CLI[CLI (cli.py)] --> Config[Config Loader (config.py)]
    CLI --> Collect[File Collector]
    CLI --> Cache[Cache (caching.py)]
    CLI --> Parser[Notebook Parser (notebook_handler.py)]
    CLI --> Manager[Parallel Manager]
    Manager --> Worker1[Worker Process]
    Manager --> Worker2[Worker Process]
    
    subgraph "Worker Process"
        Runner[runner.py] --> Analyzer[AST Analyzer (analyzer.py)]
        Analyzer --> Stats[Global statistics (global_stats.py)]
        Analyzer --> Rules[Rules Registry (rules.py)]
    end
    
    Runtime[Runtime Hooks (runtime.py)] -.-> Data[User Data]
```

## Key Design Decisions
- **AST Parsing over Regex**: We use `ast` instead of regex to reliably parse Python syntax, handle multiline statements, and traverse chained calls, ensuring lower false positive rates.
- **Parallel Architecture**: A Manager-Worker pattern using `ProcessPoolExecutor` allows several files to be analyzed at once.
- **Caching Strategy**: We use content hashing (MD5) to skip analysis of unchanged files. The main process reads and writes the cache, so workers start only for files that changed.
- **Opt-in runtime checks**: A decorator adds a check without changing the function it wraps.

## Extension Points
- **Adding Rules**: Define a new `Rule` in `rules.py` and implement the detection logic in `analyzer.py` (e.g., `visit_Call`).
- **Support New File Types**: Extend `collect_files` in `cli.py` and implement a parser in a handler module.
- **Output Formats**: Add new formatters in `cli.py` (e.g. `print_json`, `print_github`).
