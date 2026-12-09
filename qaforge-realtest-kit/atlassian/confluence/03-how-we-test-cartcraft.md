How we test CartCraft

* UI tests use Playwright with a page object. Locators live only in the page object. Prefer data-testid locators.
* Every UI test starts from an empty cart.
* Flaky tests are quarantined by QAForge; they must be fixed within one sprint.
* Every pull request needs a green "gate" check before it can be merged into main.
* Deployments to production need a person to approve them in GitHub and a green post-deploy smoke test.
* Test cases for a story live in TestRail, project CartCraft, section named after the module (for example cart.pricing).
