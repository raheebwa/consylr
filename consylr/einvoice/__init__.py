# SPDX-License-Identifier: MIT
"""Whole-ledger matching of a company's costs to the tax authority's e-invoices.

Consylr's core judges small packets. This package does the other job, the one
the core leaves out on purpose: searching a year of costs against a year of
e-invoices, deterministically, and saying for each cost whether the authority
will accept it. It is plain software throughout, with no model. Where the
evidence is thin it says so rather than guessing, as the core does.
"""
