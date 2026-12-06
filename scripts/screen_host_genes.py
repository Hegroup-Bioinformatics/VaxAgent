"""Deterministic mention screening. No model inference, no full text, no orthology conversion."""
import json,re,csv,collections,hashlib
from pathlib import Path

R=Path(__file__).resolve().parent/'host_abstract_data'
D=json.loads((R/'documents.json').read_text()); G=json.loads((R/'genes.json').read_text())
T=json.loads((R/'taxonomy.json').read_text()); I=json.loads((R/'input.json').read_text())
fallback=json.loads((R/'missing_pubmed.json').read_text())
def norm(s):
    s=s.lower().translate(str.maketrans({'α':'alpha','β':'beta','γ':'gamma','κ':'kappa'}))
    s=re.sub(r'\((?:il|ifn|tnf)\)','',s)
    return re.sub(r'[^a-z0-9]','',s)

# Generic measured protein / complex names stay generic; do not upgrade to one specific gene.
families={
 'igg':'IgG','immunoglobuling':'IgG','igg1':'IgG1','immunoglobuling1':'IgG1',
 'igg2a':'IgG2a','immunoglobuling2a':'IgG2a','igg2b':'IgG2b','igg3':'IgG3',
 'iga':'IgA','immunoglobulina':'IgA','igm':'IgM','immunoglobulinm':'IgM',
 'cd3':'CD3','cd8':'CD8','mhcii':'MHC-II','mhcclassii':'MHC-II','hlas':'HLA',
 'il12':'IL-12','interleukin12':'IL-12','il17':'IL-17','interleukin17':'IL-17',
 'nfkappab':'NF-kB','nuclearfactorkappab':'NF-kB','tgfbeta':'TGF-beta',
 'ast':'AST','aspartateaminotransferase':'AST',
}
# These strings are microbial/construct names or collision-prone names in this vaccine corpus.
microbe=re.compile(r'^(?:omp\d*|outermembraneprotein\d*|bp26|bls|s19|rb51|rev1|h38|p39|groel|sodc|usp45|stx2|ctb|choleratoxinb|ns1|virb\d+|bab\d+|bmei\d+|wrllo|wrpllo|wrl7l12|vubsod|vsb54|pedvs|vp1a?|egfp|enhancedgreenfluorescentprotein|sigmae1)$')
conserved={norm(x) for x in ['SOD','Cu-Zn superoxide dismutase','Cu-Zn SOD','Cu/Zn SOD','catalase','hsp60','HtrA','HSA','Lrp','L12','ribosomal L7/L12','ribosomal protein L7','ribosomal protein L9','Mdh','Ndk','nucleoside diphosphate kinase','MBP','maltose binding protein','AcpP','AspC','asd','mgl','S-adenosyl-l-homocysteine hydrolase','glycosyl-transferase','TF','trigger factor','P85','p18','28 kDa','CMP',"Cow's Milk Protein",'OVA','ovalbumin','rOP','HAS); has','beta-galactosidase']}
def sentence(text,start,length):
    a=max(text.rfind('. ',0,start),text.rfind('! ',0,start),text.rfind('? ',0,start))
    a=0 if a<0 else a+2
    candidates=[x for x in [text.find('. ',start+length),text.find('! ',start+length),text.find('? ',start+length)] if x>=0]
    b=min(candidates)+1 if candidates else len(text)
    return text[a:b]

def screen(mention,gid,g,text,near):
    m=norm(mention); symbol=g.get('nomenclaturesymbol') or g.get('name','')
    tax=str(g.get('organism',{}).get('taxid','')); lin=T.get(tax,{}).get('lineage','')
    if microbe.fullmatch(m) or re.search(r'(?:l7l12|l12pcdna|ribosomall7|omp\d)',m):
        return 'excluded','', '', 'R1 microbial, strain, antigen or construct-name collision'
    if g and 'Vertebrata' not in lin:
        return 'excluded','','','R2 NCBI Taxonomy is not vertebrate'
    if not gid or not g or 'error' in g:
        return 'review','','','R3 no usable NCBI Gene record; no inferred ID or species'
    if g.get('currentid') not in (None,'','0',0) or g.get('status'):
        return 'review','','','R4 discontinued/replaced gene record requires review'
    if m=='crp' and re.search(r'(?:delta|mutant|cya|salmonella)',near,re.I):
        return 'excluded','','','R5 crp in bacterial mutant context'
    if m=='has':
        return 'excluded','','','R5 ordinary word or albumin-abbreviation typo; not HAS1 evidence'
    if m=='rap1' and re.search(r'Babesia|rhoptry',text,re.I):
        return 'excluded','','','R5 RAP1 in Babesia/rhoptry antigen context; not host RAP1A'
    if m=='tpa' and re.search(r'pcmv[- /]*tpa',near,re.I):
        return 'excluded','','','R6 vector-name substring, not an independently identified host factor'
    if m in conserved:
        return 'review','','','R7 conserved/ambiguous antigen or protein name; host origin not established by name'
    if m in families:
        return 'retained_protein_group',families[m],'','R8 retain explicit protein/group label; raw specific Gene ID is not asserted'
    if m=='immunoglobulingg1andg2a':
        return 'retained_protein_group','IgG; IgG1; IgG2a','','R8 split explicit immunoglobulin classes; do not accept Gpr132 mapping'
    if m in ('mcp1',):
        target=G.get('20296',{})
        if tax=='10090' and m in {norm(v) for v in target.get('otheraliases','').split(',')}:
            return 'retained_gene','CCL2','20296','R9 MCP-1/MCP1 merged to CCL2 using mouse NCBI Gene aliases; original Mcpt1 mapping corrected'
        return 'review','','','R9 MCP-1 mapping unresolved for this taxon'
    if m=='p40':
        if re.search(r'IL[- ]?12',text,re.I):
            target=next((k for k,v in G.items() if v.get('name','').upper()=='IL12B' and str(v.get('organism',{}).get('taxid',''))==tax),'')
            if target:return 'retained_gene','IL12B',target,'R10 p40 in explicit IL-12 context merged to IL12B; species-specific NCBI subunit record'
            return 'review','','','R10 explicit IL-12p40 but no verified species-specific Gene metadata'
        return 'review','','','R10 ambiguous p40 without IL-12 context'
    if m in ('rig1',):
        return 'review','','','R11 ambiguous RIG-1/Rig1 assignment; no automatic gene correction'
    if m=='tolllikereceptor26' and symbol.upper() in ('TLR2','TLR6'):
        return 'retained_gene',symbol.upper(),gid,'R14 split explicitly stated TLR2/6 pair using its two normalized Gene IDs'
    aliases=[symbol,g.get('name',''),g.get('description',''),g.get('nomenclaturename','')]
    aliases+=re.split(r'[,|]',g.get('otheraliases',''))+g.get('otherdesignations','').split('|')
    ali={norm(x) for x in aliases if x}
    # Fixed orthographic expansions, not an orthology mapping.
    canonical=m.replace('interleukin','il').replace('interferon','ifn')
    aliasmatch=m in ali or canonical in ali
    if m in ('infgamma','ifngamma','gammainterferon','interferongamma') and symbol.upper()=='IFNG':aliasmatch=True
    if m=='highmobilitygroupbox1protein' and symbol.upper()=='HMGB1':aliasmatch=True
    if m=='colonystimulatingfactor1' and symbol.upper()=='CSF1':aliasmatch=True
    if m=='cytotoxictlymphocyteassociatedantigen4' and symbol.upper()=='CTLA4':aliasmatch=True
    if not aliasmatch:
        return 'review','','','R12 mention does not match the NCBI symbol/name/aliases after punctuation normalization'
    if symbol.upper().startswith('LOC'):
        return 'review','','','R13 uncharacterized locus; no stable display name'
    return 'retained_gene',symbol.upper(),gid,'R14 vertebrate Gene record and compatible mention/name; provisional host candidate'

evidence=[];papers=[];rawids=set();retainednames=set();genecatalog=collections.defaultdict(lambda:collections.defaultdict(set))
for pm in I['pmids']:
    doc=D.get(pm,{}); passages=doc.get('passages',[])
    absps=[p for p in passages if p.get('infons',{}).get('type')=='abstract']
    abstract='\n\n'.join(p.get('text','') for p in absps if p.get('text','').strip())
    title=' '.join(p.get('text','') for p in passages if p.get('infons',{}).get('type')=='title')
    names=set();validids=set();allids=set();species=set();review=0;nann=0;ngene=0
    for pi,p in enumerate(absps):
        text=p.get('text','');offset=p.get('offset',0)
        for a in p.get('annotations',[]):
            nann+=1
            if a.get('infons',{}).get('type')!='Gene': continue
            ngene+=1;inf=a['infons'];mention=a.get('text','')
            ids=re.findall(r'\d+',str(inf.get('identifier') or inf.get('normalized_id') or ''))
            rawids.update(ids);allids.update(ids)
            loc=a.get('locations',[{'offset':offset,'length':len(mention)}])[0]
            start=loc['offset']-offset;length=loc['length'];near=sentence(text,start,length)
            # BioC offsets must identify the actual evidence, including unnormalized mentions.
            assert text[start:start+length]==mention,(pm,mention,start,text[start:start+length])
            for gid in ids or ['']:
                g=G.get(gid,{});tax=str(g.get('organism',{}).get('taxid',''))
                status,label,approvedid,reason=screen(mention,gid,g,text,near)
                if status.startswith('retained'):
                    for name in label.split('; '):
                        names.add(name);retainednames.add(name)
                        genecatalog[name]['pmids'].add(pm);genecatalog[name]['mentions'].add(mention)
                        genecatalog[name]['rawids'].add(gid);genecatalog[name]['species'].add(g.get('organism',{}).get('scientificname',''))
                        genecatalog[name]['statuses'].add(status)
                        if approvedid:genecatalog[name]['acceptedids'].add(approvedid)
                    if approvedid:validids.add(approvedid)
                    species.add(g.get('organism',{}).get('scientificname',''))
                if status=='review':review+=1
                evidence.append([pm,pi+1,loc['offset'],length,mention,gid,g.get('name',''),g.get('description',''),tax,g.get('organism',{}).get('scientificname',''),status,label,approvedid,reason,near,f'https://www.ncbi.nlm.nih.gov/research/pubtator3/publication/{pm}',f'https://www.ncbi.nlm.nih.gov/gene/{gid}' if gid else ''])
    if not doc:status='PubTator record unavailable'
    elif not abstract:status='No abstract in PubTator record'
    elif names:status='Provisional names extracted'
    elif ngene:status='No names retained after screening'
    else:status='No Gene annotations in abstract'
    abstract_source='PubTator 3 PubMed record' if abstract else ''
    if not abstract and fallback.get(pm,{}).get('abstract'):
        abstract=fallback[pm]['abstract'];abstract_source='PubMed fallback; NOT annotated in this run'
    if not title:title=fallback.get(pm,{}).get('title','')
    papers.append([pm,title,abstract,'; '.join(sorted(names)),status,ngene,len(allids),len(names),review,'; '.join(sorted(validids,key=int)),'; '.join(sorted(species)),abstract_source,f'https://pubmed.ncbi.nlm.nih.gov/{pm}/'])

paper_map={p[0]:p for p in papers};updates=[]
for r in I['rows']:
    ps=[paper_map[p] for p in r['pmids']]
    names=sorted({n for p in ps for n in p[3].split('; ') if n})
    status='; '.join(sorted({p[4] for p in ps})) if ps else 'No PMID in source workbook'
    updates.append({'row':r['row'],'values':['; '.join(names),status]})

summary={
 'source_rows':len(I['rows']),'unique_pmids':len(I['pmids']),'rows_without_pmid':sum(not r['pmids'] for r in I['rows']),
 'pubtator_records':len(D),'pubtator_abstracts':sum(any(p.get('infons',{}).get('type')=='abstract' and p.get('text','').strip() for p in d['passages']) for d in D.values()),
 'abstracts_with_any_annotations':sum(any(p.get('infons',{}).get('type')=='abstract' and p.get('annotations') for p in d['passages']) for d in D.values()),
 'abstracts_with_gene_annotations':sum(p[5]>0 for p in papers),'raw_distinct_gene_ids':len(rawids),
 'raw_gene_mention_count':sum(p[5] for p in papers),'gene_id_evidence_rows':len(evidence),
 'distinct_provisional_names':len(retainednames),'papers_with_retained_names':sum(bool(p[3]) for p in papers),
 'rows_with_retained_names':sum(bool(r['values'][0]) for r in updates),
 'gene_metadata_records':len(G),'taxonomy_records':len(T),'pubmed_fallback_abstracts':sum(p[11].startswith('PubMed fallback') for p in papers),
 'evidence_decisions':dict(collections.Counter(e[10] for e in evidence)),
 'accepted_specific_gene_ids':len({e[12] for e in evidence if e[12]}),
 'source_sha256':hashlib.sha256(Path(I['source']).read_bytes()).hexdigest(),
 'retrieval_date_local':'2026-11-03',
}
catalog=[]
for name,v in sorted(genecatalog.items()):
    catalog.append([name,'; '.join(sorted(v['statuses'])),len(v['pmids']),'; '.join(sorted(v['pmids'],key=int)),'; '.join(sorted(v['mentions'])),'; '.join(sorted(v['acceptedids'],key=int)),'; '.join(sorted(v['rawids'],key=int)),'; '.join(sorted(v['species']))])
payload={'summary':summary,'source':I['source'],'sheet':I['sheet'],'updates':updates,'papers':papers,'evidence':evidence,'catalog':catalog}
(R/'processed.json').write_text(json.dumps(payload,ensure_ascii=False))
(R/'summary.json').write_text(json.dumps(summary,indent=2))
print(json.dumps(summary,indent=2));print('NAMES:',', '.join(sorted(retainednames)))
# Full exportable, untruncated evidence for reproducibility.
for name,header,rows in [
 ('paper_results.csv',['PMID','Title','Abstract','extracted host genes','Status','Raw Gene mentions','Raw distinct Gene IDs','Retained name count','Review evidence rows','Accepted specific Gene IDs','NCBI mapped species','Abstract source','PubMed URL'],papers),
 ('annotation_audit.csv',['PMID','Abstract passage','Offset','Length','Mention','Raw Gene ID','NCBI symbol','NCBI description','Taxonomy ID','NCBI species','Decision','Provisional name','Accepted specific Gene ID','Rule','Evidence sentence','PubTator URL','NCBI Gene URL'],evidence),
 ('provisional_names.csv',['Provisional name','Mapping level','Paper count','PMIDs','Observed mentions','Accepted specific Gene IDs','Raw PubTator Gene IDs','NCBI mapped species'],catalog)]:
    with (R/name).open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.writer(f);writer.writerow(header);writer.writerows(rows)
