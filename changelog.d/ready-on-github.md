### Features

- **`install --setup` offers to turn on Discussions and private vulnerability reporting** where the chooser of new issues links them or `answer_categories` names a category. Until now, both links of the starter led nowhere until you found the two settings. It asks for each in the terminal and changes nothing without a yes.
- **`check --github` finds a misspelt category.** A category of `[discussions] answer_categories` that the repository doesn't have got no answer, and nothing said why. The check now names it with the categories that are there.
- **`check --github` names the workflows that aren't on the default branch yet in one line,** in place of the same sentence for each.
