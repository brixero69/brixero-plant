# Brixero Plant

A small software plant run by AI agents. An order goes in as plain text. Agents plan it, write the tests, write the code, review it, commit it and deliver a package. No person stands on the line.

By [Brixero](https://brixero.com). This is our own working demo, not a client project. The orders are made up; the runs in `runs/` are real recorded runs.

## The line

1. **Planner** turns the order into exact rules.
2. **Tester** writes the tests from the rules, before any code exists.
3. **Coder** writes the module. It never sees the tests.
4. **Test bench** runs the tests in a separate process. Failures go back to the coder, three times at most.
5. **Reviewer** reads the finished work and can send it back.
6. **Release** writes the commit and the delivery notes. The plant commits to git and builds a zip with a checksum.

If a station cannot finish, the line stops and nothing is delivered.

## Run it

```
python3 server.py            # control room, http://127.0.0.1:8091
python3 plant.py order-001   # or one order in the terminal
```

Needs Python 3.9 or newer, git, and a signed-in [Claude Code](https://claude.com/claude-code) command line for new orders. The recorded runs open without it. Set `PLANT_MODEL` to change the model.

## Limits

- It builds small, single-file Python modules using the standard library.
- Agents have no tools: they return text, and the plant checks it before running it. The check blocks file, network and system imports, but it is not a security sandbox. Do not run untrusted orders outside a container.
- Passing tests and a review reduce mistakes. They do not prove the code is correct.

## Test

```
python3 test_plant.py
```

## License

MIT
