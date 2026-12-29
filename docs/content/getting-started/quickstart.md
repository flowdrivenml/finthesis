# Quick Start

Download some market data, look at it, and open it in a notebook.

## Before you start

You need network access and free disk space. Order book archives are large.

<a id="1-install-marketforge"></a>

## 1. Install FinThesis

```bash
git clone https://github.com/flowdrivenml/finthesis.git
cd finthesis
./install.sh
```

The [installer](installation.md) opens Studio on a desktop. Later, start or reopen it from the checkout with `ft studio`.

## 2. Get data

Open **Get data**, choose a source and a market, and pick a short range of days. Check the size, then start the download.

## 3. Look at it

Open **My data** and select the dataset. You can see its columns, dates and files. You can also [add a file of your own](../workflows/data.md#my-data) there.

## 4. Open it in a notebook

Open **Projects**, create a project and start a notebook from the **Exploration** template. Read your dataset by the name shown in My data.

```python
from forge.datastore import data

trades = data("mine/btc/trades")
```

## What next?

Read [your data](../workflows/data.md), [notebook templates](../research/templates.md) and the [Studio guide](../workflows/studio.md).
