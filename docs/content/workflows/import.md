# Import a project

Paste a link or drop a file on **Home** or **Projects**, and read the project before anything runs.

| You can give | Notes |
| --- | --- |
| A link from GitHub, Gist, GitLab or Hugging Face | A repository, branch, tag, commit, folder or file |
| A Colab link | Only notebooks stored on GitHub or Gist |
| A folder, ZIP, `.ipynb` or `.py` file | A folder can be copied, or used where it is |

Projects are not checked by FinThesis.

## Make it run

1. Select **Review packages**. Each package says where it was found; guesses from imports are marked.
2. Select **Make it run**. Packages go into an environment for this project alone.
3. Answer the trust question, then open a notebook. Cells do not run by themselves.

A separate environment protects your packages, not your files: trusted code can read them.

## Updates and your own data

**Check for updates** lists what changed. Your own changes are never overwritten.

For a missing data file, Studio suggests matching datasets from **My data** and says what differs. It adds them to a copy of the notebook. Results will not be the same unless the data is.

## Private repositories

Studio uses the Git access already set up on your computer, such as `gh auth login` or an SSH key. It never asks for a password or key.

## Add a badge to your repository

```md
[![Open in FinThesis](https://flowdrivenml.github.io/finthesis/assets/open-in-finthesis.svg)](https://flowdrivenml.github.io/finthesis/assets/open.html?url=https://github.com/OWNER/REPOSITORY)
```

The badge is an ordinary `https` link. The page behind it opens FinThesis or explains how to install it.

## `finthesis://` links

On a Linux desktop, run `ft studio links` once. A `finthesis://import?url=…` link then opens Studio with the address filled in. It does not download, install or run anything. `ft studio links --remove` undoes this.
