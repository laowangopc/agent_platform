"""Existing silver-bill report contracts belong to this domain only."""
from .report_html import parse_customer_html

def parse_report(content,config):
    return parse_customer_html(content,config)
