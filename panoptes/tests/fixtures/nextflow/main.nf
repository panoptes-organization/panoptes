process FASTQC {
    tag "$sample"
    errorStrategy { task.attempt < 2 ? 'retry' : 'terminate' }
    input:
    val sample
    output:
    path "${sample}.txt"
    script:
    """
    if [ "${sample}" = "s2" ] && [ ${task.attempt} -eq 1 ]; then exit 1; fi
    sleep 1
    echo ${sample} > ${sample}.txt
    """
}

process MULTIQC {
    input:
    path reports
    output:
    path "report.txt"
    script:
    """
    cat ${reports} > report.txt
    """
}

workflow {
    Channel.of('s1', 's2', 's3') | FASTQC | collect | MULTIQC
}
