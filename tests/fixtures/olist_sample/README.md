# Sample of the Olist dataset

A small part of the
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce). CI builds
the warehouse from it.

- **These are real rows of the dataset, not synthetic data.** They were selected and copied without any change.
- **Licence:** the dataset was published by Olist under
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The same licence applies to this sample.
- **Made with** `uv run olist-dw make-sample --seed 42`, from the complete files. Do not edit the files by hand:
  `manifest.json` has the size and the SHA-256 of each one.

[ADR-0008](../../../docs/adr/0008-continuous-integration.md) explains how the rows are selected.
