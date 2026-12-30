# Contributing to Loko

Thanks for helping improve Loko! Bug reports, clearer examples and new
framework templates are all welcome.

## Report a bug

Open an issue with the command you ran, what you expected and what happened.
Include your operating system, the template you used and the output of
`docker compose version`. Remove passwords, tokens and personal details
from examples and logs.

## Propose a change

1. Fork the repository, clone your fork and create a branch for your change.
2. Make your changes. For a bug fix, add a test that reproduces the problem.
   Update the [README](README.md) if the change affects how people use Loko.
3. Run the tests from the root of your clone. You'll need Git, Python 3.9+
   and OpenSSL 1.1.1+.

   ```sh
   python3 -m unittest discover -s tests
   ```

   The tests simulate Docker. If you change a Compose file or template,
   also try it with Docker in a local test project. Run the `loko` executable
   from your clone using its absolute path to test your changes.
4. Open a pull request against `main`. Describe what changed, why and how
   you tested it.

Adding support for a framework? Start with the
[template guide](README.md#add-a-framework-template) and include a sample
`.loko` configuration in your pull request.

Contributions are covered by Loko's [MIT License](LICENSE).
