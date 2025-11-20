import streamlit as st
import pandas as pd
import numpy as np
import random
import math
from io import BytesIO

st.title("Two-Stage Household Sampling")

# Upload Excel
uploaded_file = st.file_uploader("Upload sampling Excel", type=["xlsx"])
if uploaded_file:
    xls = pd.ExcelFile(uploaded_file, engine='openpyxl')
    summary_df = pd.read_excel(xls, sheet_name='Sheet1', skiprows=3)
    data_df = pd.read_excel(xls, sheet_name='New_Data')

    # Settings
    seed = st.number_input("Random Seed", value=123, step=1)
    max_villages = st.number_input("Max villages per kebele", value=2, step=1)
    mos_method = st.radio("MOS Calculation Method", ["min(E,I)", "sqrt(E*I)"])

    # Clean summary
    summary_df = summary_df.dropna(subset=['Kebele'])
    summary_df['Eligible'] = pd.to_numeric(summary_df['Eligible'], errors='coerce').fillna(0)
    summary_df['Non-Eligible'] = pd.to_numeric(summary_df['Non-Eligible'], errors='coerce').fillna(0)

    # Compute MOS
    if mos_method == "min(E,I)":
        summary_df['MOS'] = summary_df[['Eligible','Non-Eligible']].min(axis=1)
    else:
        summary_df['MOS'] = np.sqrt(summary_df['Eligible'] * summary_df['Non-Eligible'])
    summary_df['MOS'] = np.where(summary_df['MOS']==0, summary_df['Eligible']+summary_df['Non-Eligible'], summary_df['MOS'])

    # PPS selection
    random.seed(seed)
    selected_villages = []
    for kebele, group in summary_df.groupby('Kebele'):
        group = group.copy().reset_index(drop=True)
        total_mos = group['MOS'].sum()
        n_select = min(max_villages, len(group))
        picks = []
        for _ in range(n_select):
            r = random.uniform(0, total_mos)
            cum = group['MOS'].cumsum()
            idx = (cum >= r).idxmax()
            picks.append(group.loc[idx, 'Village'])
        for v in picks:
            selected_villages.append((kebele, v))

    # Stage 2 sampling
    primaries = []
    replacements = []
    alloc_summary = []

    def systematic_sample(df, n):
        if n==0 or len(df)==0:
            return pd.DataFrame()
        k = len(df)/n
        start = random.uniform(0,k)
        idx = [int(start + i*k) for i in range(n) if int(start + i*k) < len(df)]
        return df.iloc[idx]

    for kebele,village in selected_villages:
        subset = data_df[(data_df['Kebele']==kebele) & (data_df['Village']==village)]
        elig = subset[subset['Eligibility']=='Eligible']
        inelig = subset[subset['Eligibility']!='Eligible']
        target_elig = min(15, len(elig))
        target_inelig = min(15, len(inelig))
        if len(inelig)<30:
            target_inelig = 0
        prim_elig = systematic_sample(elig, target_elig)
        prim_inelig = systematic_sample(inelig, target_inelig)
        prim = pd.concat([prim_elig, prim_inelig])
        prim['Group'] = ['Eligible']*len(prim_elig)+['Ineligible']*len(prim_inelig)
        primaries.append(prim)
        rep_count = math.ceil(len(prim)*0.25)
        remaining = subset.drop(prim.index)
        rep = remaining.sample(n=min(rep_count,len(remaining)), random_state=seed)
        rep['Group'] = 'Replacement'
        replacements.append(rep)
        alloc_summary.append({'Kebele':kebele,'Village':village,'Primaries':len(prim),'Replacements':len(rep)})

    primaries_df = pd.concat(primaries) if primaries else pd.DataFrame()
    replacements_df = pd.concat(replacements) if replacements else pd.DataFrame()
    alloc_summary_df = pd.DataFrame(alloc_summary)
    selected_villages_df = pd.DataFrame(selected_villages, columns=['Kebele','Village'])

    # Summary sheet
    summary_sheet = alloc_summary_df.groupby('Kebele').agg({'Primaries':'sum','Replacements':'sum'}).reset_index()
    summary_sheet['Total'] = summary_sheet['Primaries'] + summary_sheet['Replacements']

    # Export Excel with printable workbook per kebele
    output = BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        primaries_df.to_excel(writer, sheet_name='Primaries', index=False)
        replacements_df.to_excel(writer, sheet_name='Replacements', index=False)
        selected_villages_df.to_excel(writer, sheet_name='Selected_Villages', index=False)
        alloc_summary_df.to_excel(writer, sheet_name='Allocation_Summary', index=False)
        summary_sheet.to_excel(writer, sheet_name='Summary', index=False)
        settings_log = pd.DataFrame({'Setting':['Seed','Max Villages','MOS Method'], 'Value':[seed,max_villages,mos_method]})
        settings_log.to_excel(writer, sheet_name='Settings_Log', index=False)

        # Printable workbook: one sheet per kebele
        for kebele in primaries_df['Kebele'].dropna().unique():
            kebele_data = primaries_df[primaries_df['Kebele']==kebele]
            rep_data = replacements_df[replacements_df['Kebele']==kebele]
            combined = pd.concat([kebele_data, rep_data])
            combined.to_excel(writer, sheet_name=f"{kebele[:28]}", index=False)

    st.download_button("Download Excel", data=output.getvalue(), file_name="sampling_output.xlsx")
