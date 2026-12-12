# Locked engines and license obligations

This file records selected upstream components. Packaging must preserve each dependency's license/NOTICE, reproduce an exact dependency inventory and review transitive assets. It is not a legal clearance or complete SBOM.

| Component | Locked version | Upstream and license source | Handling |
| --- | --- | --- | --- |
| Apache Jena ARQ / SHACL | 5.2.0 | https://github.com/apache/jena ; https://github.com/apache/jena/blob/jena-5.2.0/LICENSE ; https://github.com/apache/jena/blob/jena-5.2.0/NOTICE | Apache-2.0. Preserve applicable license, NOTICE, attribution and modification disclosures. |
| OWLAPI distribution | 5.1.20 | https://github.com/owlcs/owlapi ; https://github.com/owlcs/owlapi/blob/owlapi-parent-5.1.20/pom.xml | Upstream dual LGPL/Apache licensing requires checking the exact chosen artifact and all bundled dependencies. Do not assume all transitive libraries use Apache-2.0. |
| HermiT | 1.4.5.519 | https://github.com/owlcs/hermit-reasoner ; https://github.com/owlcs/hermit-reasoner/blob/master/pom.xml | LGPL-3.0 component. Keep notices, license and corresponding source availability/modified-source obligations as applicable, allow applicable replacement/relinking rights and comply with distribution conditions. The component is not relicensed as proprietary. Process separation is not an exemption. |
| KIE DMN core / FEEL | 8.44.0.Final | https://github.com/kiegroup/drools ; https://github.com/kiegroup/drools/blob/8.44.0.Final/LICENSE ; https://github.com/kiegroup/drools/blob/8.44.0.Final/NOTICE | Apache-2.0 upstream. Retain all applicable notices. |
| Jackson databind | 2.18.12 | https://github.com/FasterXML/jackson-databind/blob/jackson-databind-2.18.12/LICENSE | Apache-2.0 upstream. |
| SLF4J simple | 2.0.16 | https://github.com/qos-ch/slf4j | MIT upstream. |

The build shades runtime dependencies for reproducibility and service loading. Distribution of this jar still carries the dependencies' own terms. Before external delivery, generate Maven dependency:list and source/notice inventory from the resolved artifacts, include LGPL text and a compliant source provision for HermiT. This implementation has not granted a substitute license or certified legal compatibility for an external distribution.
