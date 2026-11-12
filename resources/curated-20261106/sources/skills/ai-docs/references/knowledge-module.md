# Knowledge Module

Use this module for Bailian/RAG knowledge bases, operation guides, FAQs, manuals, policies, field explanations, and reusable business knowledge.

## DITA-style Topic Types

- Concept: explains a business concept.
- Task: explains a procedure.
- Reference: lists fields, thresholds, statuses, formulas, or mappings.
- Troubleshooting: maps symptoms to causes and fixes.

## Required Metadata

- Topic title
- Topic type
- Product line
- System/module
- Business scenario
- Applicable role
- Effective date
- Version
- Owner
- Source document
- Related topics

## Chunking Rules

- One topic answers one business question.
- Each topic repeats enough context to be understood when retrieved alone.
- Headings must carry business meaning, not generic names like "新增" or "说明".
- Convert image-only and screenshot-only knowledge into text.
- Avoid merged tables for important knowledge.
- Add synonyms for business terms when users may search different names.

## Retrieval Tests

Create at least these question types for important topics:

- Direct question
- Synonym question
- Role-specific question
- Exception question
- Version/effective-date question
