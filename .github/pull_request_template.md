## Summary

- What changed and why?

## Type of Change

- [ ] `feat`: New feature
- [ ] `fix`: Bug fix
- [ ] `refactor`: Code or layout refactoring
- [ ] `docs`: Documentation update
- [ ] `test` / `ci` / `build` / `chore`

## Checklist

- [ ] PR title and commits follow [Conventional Commits](https://www.conventionalcommits.org/) in English (`<type>(<scope>): <summary>`)
- [ ] Documentation updates keep English and Chinese files separated (`*.md` / `*.zh-CN.md`)
- [ ] Verified compile check: `python -m compileall -q src packaging tests`
- [ ] Verified unit tests pass: `PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v`
