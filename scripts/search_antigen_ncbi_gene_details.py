from pathlib import Path
import time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
import pandas as pd

source = Path('output/antigen_ncbi_gene_ids.csv')
out = source.with_name('antigen_ncbi_gene_details.csv')
df = pd.read_csv(source, dtype=str)
column = df.columns[0]
ids = []
seen = set()
for value in df[column].fillna('').astype(str):
    for item in value.split(';'):
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            ids.append(item)

rows_by_id = {}
for start in range(0, len(ids), 200):
    batch = ids[start:start+200]
    params = {'db':'gene','id':','.join(batch),'retmode':'xml','retmax':200}
    url = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={'User-Agent':'VaxAgent/1.0 (antigen NCBI Gene lookup)'})
    with urllib.request.urlopen(req, timeout=120) as response:
        xml = response.read()
    root = ET.fromstring(xml)

    for entry in root.findall('./Entrezgene'):
        gene_id_el = entry.find('./Entrezgene_track-info/Gene-track/Gene-track_geneid')
        if gene_id_el is None:
            continue
        gene_id = (gene_id_el.text or '').strip()

        locus_tag_el = entry.find('./Entrezgene_gene/Gene-ref/Gene-ref_locus-tag')
        symbol_el = entry.find('./Entrezgene_gene/Gene-ref/Gene-ref_locus')
        prot_desc_el = entry.find('./Entrezgene_prot/Prot-ref/Prot-ref_desc')
        gene_desc_el = entry.find('./Entrezgene_gene/Gene-ref/Gene-ref_desc')
        organism_el = entry.find('./Entrezgene_source/BioSource/BioSource_org/Org-ref/Org-ref_taxname')

        locus_tag = locus_tag_el.text.strip() if locus_tag_el is not None and locus_tag_el.text else ''
        symbol = symbol_el.text.strip() if symbol_el is not None and symbol_el.text else ''
        gene_name = gene_desc_el.text.strip() if gene_desc_el is not None and gene_desc_el.text else ''
        if not gene_name and prot_desc_el is not None and prot_desc_el.text:
            gene_name = prot_desc_el.text.strip()
        organism = organism_el.text.strip() if organism_el is not None and organism_el.text else ''

        rows_by_id[gene_id] = {
            'NCBI Gene ID': gene_id,
            'Gene Symbol': symbol,
            'Gene Name': gene_name,
            'Locus Tag': locus_tag,
            'Organism': organism,
        }
    time.sleep(0.34)

result = pd.DataFrame([
    rows_by_id.get(gene_id, {'NCBI Gene ID':gene_id,'Gene Symbol':'','Gene Name':'','Locus Tag':'','Organism':''})
    for gene_id in ids
], columns=['NCBI Gene ID','Gene Symbol','Gene Name','Locus Tag','Organism'])
result.to_csv(out, index=False)
print(f'Saved: {out}')
print(f'IDs requested: {len(ids)}')
print(f'Records found: {result["Gene Symbol"].ne("").sum()}')
print(f'Records with locus tag: {result["Locus Tag"].ne("").sum()}')
print(result.head(20).to_string(index=False))
